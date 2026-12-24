"""Fail-closed technical checks for local silent drafts. Never grants approval."""
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

import numpy as np
from PIL import Image, features

if __package__:
    from . import render, benchmark
else:
    import render
    import benchmark

ROOT = Path(__file__).resolve().parent
SCRIPT = {
    'en': 'a97934e94e0093bfff11e16641babbdccfa290d43169ff551d0cfcca3e8117ef',
    'ko': '5bfaec62236fa6842df56ca7715b585f1e9f608db984fc577d00160be6d64011',
    'vi': 'b86738b3d29d44c94238282a2e73091de92f1bb912f9140b2f32eab8069c0974',
    'ja': 'fbe1cd250bb06585cd3eb4c151cf24504f84d19d1df9a6183e43056b764fc55a',
    'hi': '246db9d4757de10cbc30a1479852a12026115f9f75f19721ef207b02861e8b57',
}
TIMES = (0,5,10,15,20,26,31,37)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def script(lang, raw):
    data = json.loads(raw)
    cues = data['segments']
    require(len(cues) == 7 and len(set(s['text'] for s in cues)) == 7, 'repetition or missing cue')
    for i, cue in enumerate(cues):
        require((cue['start'], cue['end']) == TIMES[i:i+2], 'timing mismatch')
        if i in (1, 2):
            require(cue['text'].count("400") == 1, 'ratio drift')
        require(len(cue['text'])/(cue['end']-cue['start']) <= 16, 'caption rate')
        require(len(cue["text"].splitlines()) <= 3, 'caption clipping')
        names = tuple(data['labels'])
        card = render.title(lang, names, cue["text"], i)
        x0, y0, x1, y1 = card.getbbox()
        require(x0 >= 42 and x1 <= 678 and y0 >= 64 and y1 <= 1080, 'unsafe margins')
    # Anchor to the candidate text, not to a claim of editorial review.
    require(hashlib.sha256(raw).hexdigest() == SCRIPT[lang], 'changed wording needs review')
    return data


def match_cover(cover, frame):
    require(cover.shape == frame.shape, 'thumbnail dimensions')
    delta = abs(frame.astype('f') - cover)
    require(np.mean(delta) < 5 and np.mean(delta[820:1075]) < 5, 'thumbnail mismatch')


def fit_caption(card, scene):
    # Check that foreground glyph pixels actually survive video encoding.
    ink = np.asarray(card)[820:1075, :, 3] > 250
    amount = np.mean(scene[820:1075,:,:][ink].mean(axis=1) > 115)
    require(amount > .97, 'caption clipped or obscured')


def verify(lang):
    require(features.check('raqm'), 'complex-script shaping unavailable')
    data = script(lang,(ROOT/f"{lang}.json").read_bytes())
    cues = data['segments']
    vtt = "WEBVTT\n\n" + "\n\n".join(
        f"{render.stamp(s['start'])} --> {render.stamp(s['end'])}\n{s['text']}" for s in cues) + "\n"
    require(vtt == (ROOT/f'{lang}.vtt').read_text(), 'caption drift')
    video = ROOT/f'{lang}.mp4'
    info = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',video]))
    stream, = info['streams']
    fields = ('codec_name', 'width', 'height', 'pix_fmt', 'nb_frames', 'r_frame_rate')
    require(tuple(stream[k] for k in fields) == ('h264',720,1280,'yuv420p','888','24/1'), 'incompatible video')
    require(float(stream['duration']) == 37, 'wrong duration')
    keep = '+'.join(f'eq(n\\,{24*(t+1)})' for t in TIMES[:-1])
    raw = subprocess.check_output(['ffmpeg','-v','error','-xerror','-threads','2','-i',video,
        '-filter_threads','1','-vf','select='+keep,'-fps_mode','vfr','-pix_fmt','rgb24','-f','rawvideo','-'])
    frames = np.frombuffer(raw,dtype=np.uint8).reshape(len(cues),1280,720,3)
    match_cover(np.asarray(Image.open(ROOT/f'{lang}.jpg')), frames[0])
    for i, (cue, frame) in enumerate(zip(cues, frames, strict=True)):
        card = render.title(lang,tuple(data['labels']),cue['text'],i)
        fit_caption(card,frame)
    return round(max(len(c['text'])/(c['end']-c['start']) for c in cues),2)


class Tests(unittest.TestCase):
    def test_playback(self):
        for lang in SCRIPT:
            with self.subTest(lang=lang):
                print(lang, 'max characters/s',verify(lang), flush=True)

    def test_numeric_meaning_and_repetition_seeds(self):
        raw = (ROOT/'en.json').read_bytes()
        for old,new,why in [(b'400',b'40','ratio drift'), (b'closer',b'farther','changed wording')]:
            with self.assertRaisesRegex(ValueError,why):
                script('en',raw.replace(old,new))
        data = json.loads(raw)
        data['segments'][3]['text'] = data['segments'][0]['text']
        with self.assertRaisesRegex(ValueError,'repetition'):
            script('en',json.dumps(data).encode())

    def test_wrong_thumbnail_and_clipping(self):
        data = json.loads((ROOT/'en.json').read_bytes())
        card = render.title('en',tuple(data['labels']),data['segments'][0]['text'],0)
        black = np.zeros((1280,720,3),dtype=np.uint8)
        cover = np.asarray(Image.open(ROOT/'en.jpg'))
        with self.assertRaisesRegex(ValueError,'thumbnail mismatch'):
            match_cover(black,cover)
        clipped = cover.copy()
        clipped[975:] = 0
        with self.assertRaisesRegex(ValueError,'caption clipped'):
            fit_caption(card,clipped)

    def test_noisy_or_slow_profile_stops(self):
        row = dict(bytes=1000, ssim=.99, preview_seconds=1, total_cpu_seconds=1)
        for key, value in [('bytes',10**9),('ssim',.7),('preview_seconds',100),('total_cpu_seconds',100)]:
            with self.assertRaises(ValueError):
                benchmark.gate({**row, key:value})


if __name__ == '__main__':
    unittest.main(verbosity=2)
