#!/usr/bin/env python3
"""Send synthetic X input (XTest) with only ctypes + stdlib - no xdotool needed.

Written for the ARM64 target (no xdotool) so a game can be driven over ssh.

Usage: xinput.py [--display :N] <command> [args]
  clickat X Y [BUTTON]     move + click (BUTTON 1=left default)
  move X Y                 move the pointer
  click [BUTTON]           click at the current pointer position
  key NAME...              press keysyms by name (Return, space, Escape, a, ...)
  scroll UP|DOWN [N]       wheel clicks (button 4/5)
"""
import ctypes
import ctypes.util
import sys
import time

BUTTONS = {'left': 1, 'middle': 2, 'right': 3, 'up': 4, 'down': 5}


def main():
    argv = sys.argv[1:]
    disp = None
    if '--display' in argv:
        i = argv.index('--display')
        disp = argv[i + 1]
        del argv[i:i + 2]
    if not argv:
        sys.exit(__doc__)

    x11 = ctypes.CDLL(ctypes.util.find_library('X11'))
    xtst = ctypes.CDLL(ctypes.util.find_library('Xtst'))
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XStringToKeysym.restype = ctypes.c_ulong
    x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
    x11.XFlush.argtypes = [ctypes.c_void_p]
    xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                          ctypes.c_int, ctypes.c_ulong]
    xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int,
                                          ctypes.c_ulong]
    xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int,
                                       ctypes.c_ulong]

    dpy = x11.XOpenDisplay(disp.encode() if disp else None)
    if not dpy:
        sys.exit('xinput: cannot open display %s' % disp)

    def move(x, y):
        xtst.XTestFakeMotionEvent(dpy, -1, int(x), int(y), 0)
        x11.XFlush(dpy)

    def click(button):
        xtst.XTestFakeButtonEvent(dpy, button, 1, 0)
        x11.XFlush(dpy)
        time.sleep(0.06)
        xtst.XTestFakeButtonEvent(dpy, button, 0, 0)
        x11.XFlush(dpy)

    def key(name):
        ks = x11.XStringToKeysym(name.encode())
        if not ks:
            sys.exit('xinput: unknown keysym %r' % name)
        xtst.XTestFakeKeyEvent(dpy, ks, 1, 0)
        x11.XFlush(dpy)
        time.sleep(0.04)
        xtst.XTestFakeKeyEvent(dpy, ks, 0, 0)
        x11.XFlush(dpy)

    cmd = argv[0]
    if cmd == 'clickat':
        move(argv[1], argv[2])
        time.sleep(0.12)
        click(BUTTONS.get(argv[3], int(argv[3])) if len(argv) > 3 else 1)
    elif cmd == 'move':
        move(argv[1], argv[2])
    elif cmd == 'click':
        click(BUTTONS.get(argv[1], int(argv[1])) if len(argv) > 1 else 1)
    elif cmd == 'key':
        for name in argv[1:]:
            key(name)
            time.sleep(0.15)
    elif cmd == 'scroll':
        button = BUTTONS[argv[1].lower()] if argv[1].lower() in BUTTONS else (4 if argv[1] == 'UP' else 5)
        for _ in range(int(argv[2]) if len(argv) > 2 else 1):
            click(button)
            time.sleep(0.08)
    else:
        sys.exit(__doc__)
    print('xinput: %s ok' % ' '.join(argv))


if __name__ == '__main__':
    main()
