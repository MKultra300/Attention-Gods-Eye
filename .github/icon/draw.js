// osascript -l JavaScript draw.js <picture.png> <size> <app> <app> …: what this Mac itself draws for each app, side by side, on light and on dark.
ObjC.import("AppKit");
function run(argv) {
  const out = argv[0], px = parseInt(argv[1], 10), apps = argv.slice(2), gap = Math.round(px / 6), w = apps.length * (px + gap) + gap, row = px + 2 * gap;
  const rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(null, w, 2 * row, 8, 4, true, false, $.NSDeviceRGBColorSpace, 0, 0);
  for (let round = 0; round < 3; round += 1) { // at first a Mac may answer with an empty box while it still draws
    $.NSGraphicsContext.saveGraphicsState;
    $.NSGraphicsContext.setCurrentContext($.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep));
    [[0, 0.13], [1, 0.96]].forEach(([n, grey]) => {
      $.NSColor.colorWithDeviceWhiteAlpha(grey, 1).setFill;
      $.NSBezierPath.fillRect($.NSMakeRect(0, n * row, w, row));
      apps.forEach((a, i) => $.NSWorkspace.sharedWorkspace.iconForFile(a).drawInRect($.NSMakeRect(gap + i * (px + gap), n * row + gap, px, px)));
    });
    $.NSGraphicsContext.restoreGraphicsState;
    if (round < 2) delay(8);
  }
  return rep.representationUsingTypeProperties(4, $({})).writeToFileAtomically(out, true) ? "drawn" : "not written";
}
