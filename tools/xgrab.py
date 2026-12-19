#!/usr/bin/env python3
"""Grab ONE X window (not the root) to a PNG with ctypes only, and print its geometry.

Why this exists next to xshot.py: on gamescope's Xwayland, XGetImage on the *root*
returns NULL (BadMatch), but a top-level game window grabs fine.  The printed
`abs=x,y` allows window-relative coordinates to be translated to root coordinates for
XTest clicks (xinput.py clickat).

Usage: xgrab.py OUT.png WINDOW_ID [DISPLAY] [--max N]     (WINDOW_ID takes 0x... too)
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
    args = sys.argv[1:]
    maxw = 0
    if '--max' in args:
        i = args.index('--max')
        maxw = int(args[i + 1])
        del args[i:i + 2]
    if len(args) < 2:
        sys.exit(__doc__)
    out = args[0]
    win = ctypes.c_ulong(int(args[1], 0))
    disp = args[2] if len(args) > 2 else None

    x11 = ctypes.CDLL(ctypes.util.find_library('X11'))
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XGetImage.restype = ctypes.POINTER(XImage)
    x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                              ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
    proto = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    _keep = proto(lambda d, e: print('xgrab: X protocol error (ignored)') or 0)
    x11.XSetErrorHandler.argtypes = [proto]
    x11.XSetErrorHandler(_keep)

    dpy = x11.XOpenDisplay(disp.encode() if disp else None)
    if not dpy:
        sys.exit('xgrab: cannot open display %s' % disp)

    x11.XGetGeometry.restype = ctypes.c_int
    x11.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                 ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                                 ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint),
                                 ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
                                 ctypes.POINTER(ctypes.c_uint)]
    x11.XTranslateCoordinates.restype = ctypes.c_int
    x11.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                                          ctypes.c_int, ctypes.c_int,
                                          ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                          ctypes.POINTER(ctypes.c_ulong)]
    g_root = ctypes.c_ulong()
    gx, gy = ctypes.c_int(), ctypes.c_int()
    gw, gh, gb, gd = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    x11.XGetGeometry(dpy, win, ctypes.byref(g_root), ctypes.byref(gx), ctypes.byref(gy),
                     ctypes.byref(gw), ctypes.byref(gh), ctypes.byref(gb), ctypes.byref(gd))
    tx, ty = ctypes.c_int(), ctypes.c_int()
    child = ctypes.c_ulong()
    x11.XTranslateCoordinates(dpy, win, g_root, 0, 0, ctypes.byref(tx), ctypes.byref(ty),
                              ctypes.byref(child))
    w, h = int(gw.value), int(gh.value)
    if w <= 0 or h <= 0:
        sys.exit('xgrab: window 0x%x has no geometry (%dx%d)' % (win.value, w, h))

    img = x11.XGetImage(dpy, win, 0, 0, w, h, ctypes.c_ulong(0xffffffff), 2)
    if not img:
        sys.exit('xgrab: XGetImage NULL for window 0x%x (%dx%d)' % (win.value, w, h))
    im = img.contents
    bpp = max(8, im.bits_per_pixel) // 8
    stride = im.bytes_per_line or (im.width * bpp)

    def shift(mask):
        return 0 if not mask else ((mask & -mask).bit_length() - 1)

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
    print('xgrab: %s win=0x%x abs=%d,%d size=%dx%d depth=%d step=%d'
          % (out, win.value, tx.value, ty.value, w, h, gd.value, step))


if __name__ == '__main__':
    main()
