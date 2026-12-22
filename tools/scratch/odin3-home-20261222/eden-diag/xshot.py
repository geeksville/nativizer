#!/usr/bin/env python3
"""Grab an X display to a PNG using only ctypes + stdlib - no xwd/ImageMagick needed.

Written for the ARM64 target, which has no X utilities but does have python3, libX11
and libXtst.  Handy when a game must be driven/inspected over ssh.

Usage: xshot.py OUT.png [DISPLAY]        (DISPLAY may also come from the environment)
       xshot.py OUT.png :1 --max 1600    (downscale so the file stays small)
"""
import ctypes
import ctypes.util
import struct
import sys
import zlib


class XImage(ctypes.Structure):
    _fields_ = [
        ('width', ctypes.c_int), ('height', ctypes.c_int),
        ('xoffset', ctypes.c_int), ('format', ctypes.c_int),
        ('data', ctypes.c_void_p), ('byte_order', ctypes.c_int),
        ('bitmap_unit', ctypes.c_int), ('bitmap_bit_order', ctypes.c_int),
        ('bitmap_pad', ctypes.c_int), ('depth', ctypes.c_int),
        ('bytes_per_line', ctypes.c_int), ('bits_per_pixel', ctypes.c_int),
        ('red_mask', ctypes.c_ulong), ('green_mask', ctypes.c_ulong),
        ('blue_mask', ctypes.c_ulong),
    ]


def write_png(path, width, height, rows):
    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    raw = b''.join(b'\x00' + r for r in rows)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)))
        f.write(chunk(b'IDAT', zlib.compress(raw, 6)))
        f.write(chunk(b'IEND', b''))


def main():
    args = [a for a in sys.argv[1:] if a != '--max']
    maxw = 0
    if '--max' in sys.argv:
        maxw = int(sys.argv[sys.argv.index('--max') + 1])
        args = [a for a in args if a != str(maxw)]
    out = args[0] if args else 'shot.png'
    disp = args[1] if len(args) > 1 else None

    x11 = ctypes.CDLL(ctypes.util.find_library('X11'))
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XGetImage.restype = ctypes.POINTER(XImage)
    x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                              ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
    x11.XGetPixel.restype = ctypes.c_ulong

    dpy = x11.XOpenDisplay(disp.encode() if disp else None)
    if not dpy:
        sys.exit('xshot: cannot open display %s' % disp)

    # Xlib's default error handler exits the process; ignore protocol errors instead
    # so a failed grab reports the geometry it used rather than dying mid-request.
    proto = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def _on_error(_dpy, _ev):
        print('xshot: X protocol error (ignored)')
        return 0

    _keep = proto(_on_error)
    x11.XSetErrorHandler.argtypes = [proto]
    x11.XSetErrorHandler(_keep)

    x11.XDefaultScreen.restype = ctypes.c_int
    x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
    x11.XDisplayWidth.restype = ctypes.c_int
    x11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDisplayHeight.restype = ctypes.c_int
    x11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
    root = x11.XDefaultRootWindow(dpy)
    screen = x11.XDefaultScreen(dpy)
    w = x11.XDisplayWidth(dpy, screen)
    h = x11.XDisplayHeight(dpy, screen)
    if w <= 0 or h <= 0:
        sys.exit('xshot: bad geometry %dx%d on screen %d' % (w, h, screen))

    img = x11.XGetImage(dpy, root, 0, 0, w, h, ctypes.c_ulong(0xffffffff), 2)  # ZPixmap
    if not img:
        sys.exit('xshot: XGetImage returned NULL for %dx%d on screen %d' % (w, h, screen))
    im = img.contents
    bpp = max(8, im.bits_per_pixel) // 8
    stride = im.bytes_per_line or (im.width * bpp)

    def shift(mask):
        if not mask:
            return 0
        return (mask & -mask).bit_length() - 1

    rs, gs, bs = shift(im.red_mask), shift(im.green_mask), shift(im.blue_mask)
    buf = ctypes.string_at(im.data, stride * im.height)
    step = 1
    if maxw and im.width > maxw:
        step = max(2, (im.width + maxw - 1) // maxw)

    rows = []
    for y in range(0, im.height, step):
        row = bytearray()
        line = y * stride
        for x in range(0, im.width, step):
            o = line + x * bpp
            px = int.from_bytes(buf[o:o + bpp], 'little')
            row += bytes(((px & im.red_mask) >> rs & 0xff,
                          (px & im.green_mask) >> gs & 0xff,
                          (px & im.blue_mask) >> bs & 0xff))
        rows.append(bytes(row))
    write_png(out, len(rows[0]) // 3, len(rows), rows)
    print('xshot: %s  %dx%d (source %dx%d, step %d, %d bytes)'
          % (out, len(rows[0]) // 3, len(rows), im.width, im.height, step,
             (lambda p: __import__('os').path.getsize(p))(out)))


if __name__ == '__main__':
    main()
