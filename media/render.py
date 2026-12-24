"""Original analytic eclipse illustrations and a small timed film renderer.

No downloaded assets, network, user accounts or model APIs. See README.md.
"""
import argparse
import functools
import json
import math
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image as Im, ImageDraw, ImageFont, ImageChops
from scipy.ndimage import gaussian_filter1d

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 720, 1280
NAVY = (3, 9, 19)
GOLD = (255, 199, 112)
IVORY = (255, 247, 226)
ICE = (176, 218, 234)
rng = np.random.default_rng(802024)
layers = functools.lru_cache(maxsize=None)


def field(w, h, cells):
    raw = rng.normal(0, 1, (max(2, int(h * cells / w)), cells)).astype("f")
    return np.asarray(Im.fromarray(raw).resize((w, h), Im.Resampling.BICUBIC))


def texture(w, h):
    return sum(wt * field(w, h, cells) for cells, wt in
               [(5, .4), (11, .26), (22, .19), (50, .14), (128, .1), (256, .07), (480, .05)])


def image(a):
    return Im.fromarray(a.clip(0, 255).astype("uint8"))


def rgb(arr):
    return np.array(arr, dtype=np.float32)


@layers
def sky(sunset):
    w, h = WIDTH, HEIGHT
    y, x = np.mgrid[:h, :w].astype("f")
    if sunset:
        colors = [(.0, "#061023"), (.27, "#122d43"), (.423, "#366075"),
                  (.503, "#bd7256"), (.533, "#ffa653"), (.565, "#071120"), (1, "#020710")]
    else:
        colors = [(.0, "#030813"), (.23, "#0d2237"), (.47, "#0d2335"),
                  (.58, "#071425"), (.8, "#040b16"), (1, "#020711")]
    gradient = Im.new("RGB", (1, len(colors)))
    for i, (_, c) in enumerate(colors):
        gradient.paste(c, (0, i, 1, i + 1))
    a = np.stack([np.interp(y / h, [s[0] for s in colors], ch)
                  for ch in np.asarray(gradient)[:, 0].T], axis=2).astype("f")
    mist = texture(w, h)
    if sunset:
        clouds = np.array(Im.fromarray(mist).resize((w, h // 4)))
        mist[380:700] += clouds * 1.3
    v = np.exp(-((y - 390)**2 / 190000 + (x - 360)**2 / 260000))
    a += (mist * v)[..., None] * [11, 19, 20]
    a *= (.78 + .22 * v)[..., None]
    a += rng.normal(0, 1.55, (h, w, 1))
    f = image(a)
    d = ImageDraw.Draw(f)
    for _ in range(890):
        sx, sy = rng.integers((0, 0), (w, 750 if not sunset else 530))
        light = int(rng.uniform(.04, .68) * 255 * min(1, sy / 100, (760 - sy) / 110))
        d.point((sx, sy), (light * 4 // 5, light, light + 14))
        if light > 143:
            d.ellipse((sx - 1, sy - 1, sx + 1, sy + 1), fill=(light, light, light))
    return f


@layers
def star():
    """White-hot disk, radial streamers and an asymmetric gold corona."""
    size = 1200
    y, x = (np.mgrid[:size, :size].astype("f") - (size - 1) / 2) / 178
    r, a = np.hypot(x, y), np.arctan2(x, y)
    granules = texture(size, size)
    dr = r - 1 - granules * .006
    t = np.maximum(dr, 0)
    angles = (a + math.pi) / (2 * math.pi)
    stream = np.zeros_like(r)
    for n, weight, bend in [(25, .38, .01), (75, .2, .004), (200, .2, .002), (850, .18, .001)]:
        values = rng.standard_normal(n)
        cycle = gaussian_filter1d(values, .65, mode="wrap")
        phase = angles + np.sin(a * 13 + t * 4) * t * bend
        stream += weight * np.interp(phase, np.arange(n) / n, cycle, period=1)
    length = (.38 + stream*.65).clip(.08, 1.1) + .22 * np.sin(a + .45)**4
    halo = (np.exp(-t / length) * (1.15 + stream*.52) * .7 +
            .58 * np.exp(-t * 8) + 1.1 * np.exp(-t * 53))
    halo *= (1 - ((r - 2.3) / .95).clip(0, 1))
    corona = halo[..., None] * rgb([207, 152, 85])
    corona += np.exp(-t * 36)[..., None] * rgb([210, 209, 180])
    corona += ((granules * .04) * halo)[..., None] * rgb([210, 167, 111])
    # Angular prominences at the chromosphere.
    jets = (np.abs(np.sin(33*a) + np.cos(97*a))**4 * np.exp(-t * 32))
    corona += jets[..., None] * rgb([22, 3, 1])
    surface = rgb([255, 219, 143]) + (granules * 19 - 67 * np.maximum(0, r)**7)[..., None] * [0, .8, 1]
    surface += rng.standard_normal((size, size, 1)) * [3, 7, 6]
    surface += np.exp(np.minimum(dr, 0) * 105)[..., None] * rgb([0, 97, 161])
    return image(np.where((dr <= 0)[..., None], surface, corona))


@layers
def moon():
    size = 500
    y, x = (np.mgrid[:size, :size].astype("f") - (size - 1) / 2) / (size / 2)
    r = np.hypot(x, y)
    z = np.sqrt((1 - r**2).clip(0, 1))
    terrain = texture(size, size)
    for _ in range(480):
        u, v = rng.uniform(-1, 1, 2)
        if u*u + v*v > .96:
            continue
        radius = int(rng.uniform(2, 32)**1.5 * .225 + 1)
        a, b = int((u+1)*250), int((v+1)*250)
        box = np.s_[max(0,b-radius-3):b+radius+4, max(0,a-radius-3):a+radius+4]
        cx, cy = (x[box]-u)*250/radius, (y[box]-v)*250/radius
        rr = np.hypot(cx, cy)
        terrain[box] += (.15 - .32*cx) * np.exp(-20 * (rr - .8)**2) - .24 * (rr < .7)
    shade = ((z * .9 - x * .27 - y * .36).clip(.03, 1) ** .5) * (terrain * .45 + 1)
    disk = image(rgb([15, 22, 35]) + shade[..., None] * rgb([146, 160, 163]))
    disk.putalpha(image((1 - r) * 255 * 180))
    return disk


@layers
def city():
    """Dallas silhouette with stepped office towers and Reunion Tower."""
    f = Im.new("RGBA", (WIDTH, HEIGHT))
    d = ImageDraw.Draw(f)
    for i, tone in enumerate([(81, 67, 70), (39, 44, 55), (13, 24, 34)]):
        x = -12
        while x < WIDTH:
            w = int(rng.integers(8, 48))
            base = int(rng.integers(650 + 23*i, 699 + 20*i))
            d.rectangle((x, base, x+w, 792), tone)
            d.line((x+w-4, base-9, x+w-4, base), tone)
            x += w
    tone = NAVY
    for x, y, w in [(5, 635, 38), (212, 643, 32), (271, 598, 39), (317, 560, 47),
                    (375, 640, 31), (425, 615, 54), (489, 592, 37), (531, 673, 31), (590, 633, 72)]:
        d.rectangle((x, y, x+w, 766), tone)
        if x == 317:
            d.line([(x, y+135), (x, y), (x+w, y), (x+w, y+135)], (107, 194, 179), 2)
            d.line((x+29,y,x+29,y+110), (80, 144, 134))
        elif x == 489:
            d.polygon([(x,y+9),(x+32,548),(x+w,y+9)], tone)
        else:
            d.rectangle((x+6,y-7,x+w-6,y), tone)
        for k in range(x+4, x+w-3, 6):
            for j in range(y+7, 736, 7):
                if rng.random() < .24:
                    d.line((k, j, k+2, j), fill=(int(rng.integers(133, 253)), 124, 73))
    for x in (117, 121, 126, 129):
        d.line((x, 580, x, 746), fill=tone, width=3)
    d.ellipse((101, 560, 145, 604), fill=tone)
    for x in range(-18, 19, 6):
        for y in range(-18, 19, 6):
            if x*x + y*y < 416:
                d.ellipse((122+x, 581+y, 124+x, 583+y), GOLD)
    for y in range(722, 795):
        d.line((0, y, WIDTH, y), (*NAVY, min(255,int(255*((y-722)/55)**.5))))
    d.rectangle((0, 794, WIDTH, HEIGHT), NAVY)
    return f


def umbra(radius):
    size = 2 * radius + 2
    mask = Im.new("L", (size*3, size*3))
    ImageDraw.Draw(mask).ellipse((3,3,size*3-4,size*3-4), fill=255)
    return mask.resize((size,size), Im.Resampling.LANCZOS)


@layers
def flare():
    y, x = np.mgrid[-230:231,-330:331]
    d = np.hypot(x, y)
    glow = np.exp(-d/50) + 2*np.exp(-d/11)
    glow += .56*np.exp(-np.hypot(x/96,y/1.9)) + .37*np.exp(-np.hypot(x/2,y/44))
    return image(glow[..., None] * rgb([255,224,170]))


@layers
def scaled(name, size):
    return {'sun':star, 'moon':moon}[name]().resize((size,size), Im.Resampling.LANCZOS)


def add(f, lamp, x, y):
    u, v = int(x - lamp.width // 2), int(y - lamp.height // 2)
    region = f.crop((u,v,u + lamp.width,v + lamp.height))
    f.paste(ImageChops.screen(region,lamp), (u,v))


def sun(f, x, y, r):
    add(f, scaled("sun", round(r*1200/178)), x, y)


def lunar(f, x, y, r):
    im = scaled("moon", r*2)
    f.paste(im, (round(x-r), round(y-r)), im)


@layers
def earth():
    size = 1140
    y, x = (np.mgrid[:size,:size].astype("f") - size/2) / (size/2)
    dist = np.hypot(x, y)
    z = np.sqrt((1-dist**2).clip(0))
    t = texture(size,size)
    cloud = ((t-.13)*1.6).clip(0,.97)
    color = rgb([6,40,79]) + ((t+.35)*.9).clip(0,.9)[...,None] * rgb([35,67,55])
    color += cloud[...,None] * rgb([174,190,199])
    color *= ((-y+x*.13+.7*z).clip(.11,1))[...,None]
    color += (np.exp((dist-1).clip(-1,0)*45))[...,None] * rgb([66,111,149])
    f = image(color)
    f.putalpha(image((1-dist)*255*210))
    return f


@layers
def texas():
    f = sky(False).copy()
    d = ImageDraw.Draw(f)
    # Approximate Texas border in lon/lat, illustrative rather than a contact map.
    points = [(-106.6,31.8),(-103,31.8),(-103,36.5),(-100,36.5),(-100,34.55),
              (-99,34.2),(-98.5,34.15),(-98.1,34),(-97.5,33.9),(-96.9,33.94),
              (-96.4,33.75),(-95.5,33.92),(-94.7,33.9),(-94.0,33.55),(-94,31.95),
              (-93.63,31.3),(-93.75,30.1),(-93.85,29.7),(-95.1,29.1),(-96.9,28.3),
              (-97.37,27.65),(-97.4,26.9),(-97.15,25.93),(-97.55,25.82),(-98.93,26.4),
              (-99.54,27.5),(-100.4,28.65),(-100.9,29.35),(-101.6,29.77),(-102.4,29.81),
              (-102.8,29.14),(-103.33,28.97),(-104.35,29.57),(-104.6,30.14),(-105.46,30.75)]
    def proj(p):
        x, y = p
        return round(360+(x+100)*45), round(453-(y-31)*50)
    coords = list(map(proj, points))
    d.polygon(coords, fill=(21,60,78))
    for x in range(0,720,45):
        d.line((x, 160, x, 740), (20,49,64))
    for y in range(153,741,50):
        d.line((0, y, 720, y), (20,49,64))
    d.line(coords + [coords[0]], ICE, 2)
    return f


@layers
def typeface(lang, px, heavy=False):
    root = "/usr/share/fonts"
    style = "Bold" if heavy else "Regular"
    if lang in ("ko", "ja"):
        return ImageFont.truetype(f"{root}/opentype/noto/NotoSansCJK-{style}.ttc", px,
                                  index=1 if lang == "ko" else 0)
    script = "Devanagari" if lang == "hi" else ""
    return ImageFont.truetype(f"{root}/truetype/noto/NotoSans{script}-{style}.ttf", px)


def label(f, text, pos, size=23, lang="en", color=IVORY, bold=True):
    d = ImageDraw.Draw(f)
    d.text(pos,text,font=typeface(lang,size,bold),fill=color,anchor="mm",stroke_width=2 if size<30 else 0,stroke_fill=NAVY)


@layers
def scene(i):
    f = sky(i in (0,6)).copy()
    if i in (0,6):
        sun(f,360,345,154)
    elif i == 1:
        sun(f,200,426,204)
    elif i == 2:
        sun(f,360,228,69)
        d = ImageDraw.Draw(f)
        for y in range(316,690,17):
            d.line((360,y,360,y+7),GOLD,2)
        planet = earth()
        f.paste(planet, (-210, 640), planet)
    elif i == 3:
        sun(f,203,431,121)
    elif i == 4:
        return texas()
    elif i == 5:
        sun(f,360,405,178)
    return f


@layers
def shadow_mask(r):
    return umbra(r)


@layers
def track():
    f = Im.new("RGBA", (WIDTH,HEIGHT))
    d = ImageDraw.Draw(f)
    d.line((159,727,624,171), (245,177,77,91), width=69)
    for dx in (-44,44):
        d.line((159+dx,727,624+dx,171), (*GOLD,192), width=2)
    return f


@layers
def shadow():
    yy,xx = np.mgrid[-165:166,-165:166]
    r = np.hypot(xx,yy)
    return image(225*np.exp(-(r/77)**2))


def ease(t):
    x = min(1,max(0,t))
    return x*x*(3-2*x)


def motion(i, p, lang, names):
    f = scene(i).copy()
    d = ImageDraw.Draw(f)
    if i in (0,5,6):
        x,y,r = (360,405,178) if i == 5 else (360,345,154)
        shift = [-14 * (1-ease(p*1.4)), 0,0,0,0, -99 + 47*p, 15*ease((p-.5)*2)][i]
        mask = shadow_mask(r+2)
        f.paste((1,5,13), (round(x+shift-r-3), round(y+shift*.26-r-3)), mask)
        if i != 5:
            side = -1 if i==6 else 1
            glow = flare().point(lambda v: v * (.24+.76*min(1,abs(shift)/11)))
            add(f, glow, x+side*(r-4), y+side*35)
            f.paste(city(), mask=city())
    elif i==1:
        d.line((42,426,358,426), (129, 73, 31), 2)
        for sx in [42,358]:
            d.line((sx,420,sx,432), (129, 73, 31), 2)
        label(f,names[0],(205,672),25,lang)
        lunar(f,569,426,6)
        r = 26 + 3*math.sin(p*6)
        d.ellipse((569-r,426-r,569+r,426+r),outline=ICE, width=2)
        d.line((569,460,569,637), ICE)
        label(f,names[1],(568,672),25,lang)
    elif i==2:
        lunar(f,360,574,34)
        label(f,names[0],(523,230),25,lang,GOLD)
        label(f,names[1],(509,575),25,lang,ICE)
        label(f,names[2],(360,687),25,lang)
        y = 314+212*p
        d.ellipse((356,y-4,364,y+4), fill=IVORY)
    elif i==3:
        lunar(f,517,431,124)
        for sy in [308,554]:
            d.line((105,sy,615,sy), ICE, 1)
        label(f,names[0],(203,623),25,lang,GOLD)
        label(f,names[1],(517,623),25,lang,ICE)
    elif i==4:
        f.paste(track(), mask=track())
        fy = 712 - 535*ease(p)
        fx = 159+(727-fy)*465/556
        f.paste((0,3,10), (round(fx)-165,round(fy)-165), shadow())
        d.ellipse((fx-34,fy-34,fx+34,fy+34), fill=(1,6,16))
        d.line((455,363,409,300,329,300),IVORY,2)
        d.ellipse((450,358,462,370),fill=GOLD)
        d.ellipse((445,353,467,375),outline=GOLD,width=2)
        label(f,names[3],(364,274),23,lang)
        label(f,names[4],(276,446),24,lang,ICE)
    if i in (1,2):
        f.paste(NAVY, (0, 0, WIDTH, HEIGHT), fade())
    return f


@layers
def fade():
    mask = Im.new("L",(1,HEIGHT))
    for y in range(HEIGHT):
        mask.putpixel((0,y),round(255*ease((y - 650)/145)))
    return mask.resize((WIDTH,HEIGHT))


def stamp(t):
    return f"00:00:{int(t):02d}.{round(t*1000)%1000:03d}"


def save_text(lang, data, out):
    if out.resolve() != HERE:
        (out/f"{lang}.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    (out/f"{lang}.vtt").write_text("WEBVTT\n\n"+"\n\n".join(
        f"{stamp(s['start'])} --> {stamp(s['end'])}\n{s['text']}" for s in data["segments"]
    )+"\n")


@layers
def title(lang, names, text, i):
    f = Im.new("RGBA", (WIDTH, HEIGHT))
    d = ImageDraw.Draw(f)
    lines = text.splitlines()
    font = 50 if i == 0 else 44
    while max(typeface(lang, font, True).getlength(l) for l in lines) > 616:
        font -= 1
    assert font >= 32, (lang,i,font,text)
    h = int(font*(1.49 if lang=="hi" else 1.38))
    start = 937 - (len(lines)-1)*h/2 if i else 946 - (len(lines)-1)*h/2
    for j,line in enumerate(lines):
        label(f,line,(360,start+j*h),font,lang,GOLD if j==len(lines)-1 else IVORY)
    # A small open sun mark anchors the dateline.
    for angle in range(0,360,30):
        a = math.radians(angle)
        d.line((73+16*math.cos(a),105+16*math.sin(a),
                73+21*math.cos(a),105+21*math.sin(a)), GOLD, 2)
    d.ellipse((63,95,83,115),outline=IVORY,width=2)
    d.text((116,105), names[5], fill=IVORY,font=typeface(lang,22,True),anchor="lm")
    d.text((660,105), names[6],fill=GOLD,font=typeface(lang,22,True),anchor="rm")
    if i == 0 or i == 6:
        caption = names[7]
    else:
        caption = names[8] if i in (1,2,4) else names[9] if i==3 else names[10]
    label(f, caption,(360,803),21,lang,ICE)
    return f


def frame(lang, data, i, p, t, size=(720,1280)):
    names = tuple(data['labels'])
    text = data['segments'][i]['text']
    f = motion(i,p,lang,names)
    # A slow optical push. Keep the lettering fixed and sharp.
    z = 1.005 + .055*(p if i in (0,1,4,6) else 1-p)
    x, y = (1-1/z)*360, (1-1/z)*402
    f = f.resize(size,Im.Resampling.BILINEAR,(x,y,x+720/z,y+1280/z))
    card = title(lang,names,text,i)
    if size != (720,1280):
        card = card.resize(size,Im.Resampling.LANCZOS)
    f.paste(card,(0,0),card)
    ratio = size[0]/720
    d = ImageDraw.Draw(f)
    for n,s in enumerate(data['segments']):
        length = (t-s['start'])/(s['end']-s['start'])
        u, v = (107+73*n)*ratio, 1106*ratio
        d.rectangle((u,v,u+65*ratio,v+3*ratio),(50,70,85))
        if length>0:
            d.rectangle((u,v,u+65*ratio*min(1,length),v+3*ratio),GOLD)
    return f


def render(lang, out=HERE, size=(720,1280), fps=24, preset='veryfast', preview=False):
    start = time.perf_counter()
    data = json.loads((HERE/f"{lang}.json").read_text())
    out.mkdir(exist_ok=True, parents=True)
    save_text(lang, data, out)
    duration = data['segments'][-1]['end']
    if preview:
        sheet = Im.new("RGB",(7*315,560))
        for i,s in enumerate(data['segments']):
            f = frame(lang,data,i,.4,s['start']+2)
            sheet.paste(f.resize((315,560),Im.Resampling.LANCZOS),(i*315,0))
        sheet.save(out/f"{lang}-sheet.jpg", quality=93)
        return
    video = out/f"{lang}.mp4"
    args = ['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24',
            '-s', f'{size[0]}x{size[1]}','-r',str(fps),'-i','-','-an','-c:v','libx264',
            '-threads','2','-preset',preset,'-crf','18','-pix_fmt','yuv420p','-movflags','+faststart',str(video)]
    i = 0
    with subprocess.Popen(args, stdin=subprocess.PIPE) as ff:
        for n in range(fps*duration):
            t = n/fps
            if t>=data['segments'][i]['end']:
                i+=1
            s = data['segments'][i]
            p = (t-s['start'])/(s['end']-s['start'])
            f = frame(lang,data,i,p,t,size)
            if n==fps:
                f.save(out/f"{lang}.jpg",quality=96)
            ff.stdin.write(f.tobytes())
        ff.stdin.close()
        if ff.wait():
            raise RuntimeError(video)
    print(lang, video.stat().st_size, round(time.perf_counter()-start,3), flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('langs',nargs='*',default=['en'])
    ap.add_argument('--sheet',action='store_true')
    ap.add_argument('--out',type=Path,default=HERE)
    opt = ap.parse_args()
    for lang in opt.langs:
        render(lang, opt.out, preview=opt.sheet)
