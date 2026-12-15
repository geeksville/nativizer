#!/usr/bin/env python3
"""Raise + activate an X11 window by name, using ctypes/libX11.

Game Mode keeps the Steam UI focused when a game was not started by Steam, so a
window opened from a shell renders but is never shown or receives input. This
helper lists the windows on a display and asks the X server / gamescope's XWM to
raise and activate the one whose name matches.

usage: tools/xfocus.py [--display :0] [--match Eden] [--list]

Needs only libX11 (present on any Xwayland session); no extra packages.
"""

import argparse
import ctypes
import ctypes.util
import sys

RevertToParent = 2
CurrentTime = 0
SubstructureRedirectMask = 1 << 20
SubstructureNotifyMask = 1 << 19
ClientMessage = 33


class XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


class XEvent(ctypes.Union):
    _fields_ = [("xclient", XClientMessageEvent), ("pad", ctypes.c_long * 24)]


class XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("border_width", ctypes.c_int), ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong),
        ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


def describe(lib, display, window, title):
    attrs = XWindowAttributes()
    lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XWindowAttributes)]
    if not lib.XGetWindowAttributes(display, window, ctypes.byref(attrs)):
        return f"0x{window:x} {title!r} <attributes unavailable>"
    state = {0: "unmapped", 1: "unviewable", 2: "viewable"}.get(attrs.map_state, "?")
    return (f"0x{window:x} {title!r} {attrs.width}x{attrs.height}+{attrs.x}+{attrs.y} "
            f"depth {attrs.depth} {state} override_redirect={attrs.override_redirect}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--display", default=":0")
    parser.add_argument("--match", default="Eden")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--info", action="store_true", help="show geometry/map state")
    parser.add_argument("--fullscreen", action="store_true",
                        help="move/resize the match to cover the root window")
    args = parser.parse_args()

    lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XQueryTree.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint),
    ]
    lib.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
    lib.XFree.argtypes = [ctypes.c_void_p]
    lib.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    lib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    lib.XInternAtom.restype = ctypes.c_ulong
    lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.POINTER(XEvent)]
    lib.XFlush.argtypes = [ctypes.c_void_p]
    lib.XDefaultRootWindow.restype = ctypes.c_ulong
    lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]

    display = lib.XOpenDisplay(args.display.encode())
    if not display:
        sys.exit(f"xfocus: cannot open display {args.display}")
    root = lib.XDefaultRootWindow(display)

    root_ret = ctypes.c_ulong()
    parent = ctypes.c_ulong()
    children = ctypes.POINTER(ctypes.c_ulong)()
    count = ctypes.c_uint()
    if not lib.XQueryTree(display, root, ctypes.byref(root_ret), ctypes.byref(parent),
                          ctypes.byref(children), ctypes.byref(count)):
        sys.exit("xfocus: XQueryTree failed")

    matches = []
    for index in range(count.value):
        window = children[index]
        name = ctypes.c_char_p()
        title = ""
        if lib.XFetchName(display, window, ctypes.byref(name)) and name.value:
            title = name.value.decode("utf-8", "replace")
            lib.XFree(name)
        if args.list:
            print(f"0x{window:x} {title!r}")
        if args.info:
            print(describe(lib, display, window, title))
        if args.match.lower() in title.lower():
            matches.append((window, title))

    if args.list:
        return 0
    if not matches:
        print(f"xfocus: no window matching {args.match!r} on {args.display}")
        return 1

    for window, title in matches:
        print(f"xfocus: raising 0x{window:x} {title!r}")
        if args.fullscreen:
            lib.XMoveResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
                                              ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
            lib.XDefaultScreen.argtypes = [ctypes.c_void_p]
            lib.XDefaultScreen.restype = ctypes.c_int
            lib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.XDisplayWidth.restype = ctypes.c_int
            lib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.XDisplayHeight.restype = ctypes.c_int
            screen = lib.XDefaultScreen(display)
            width = lib.XDisplayWidth(display, screen)
            height = lib.XDisplayHeight(display, screen)
            print(f"xfocus: resizing to {width}x{height}+0+0")
            lib.XMoveResizeWindow(display, window, 0, 0, width, height)
        lib.XRaiseWindow(display, window)
        lib.XSetInputFocus(display, window, RevertToParent, CurrentTime)

        event = XEvent()
        event.xclient.type = ClientMessage
        event.xclient.send_event = 1
        event.xclient.display = display
        event.xclient.window = window
        event.xclient.message_type = lib.XInternAtom(display, b"_NET_ACTIVE_WINDOW", False)
        event.xclient.format = 32
        event.xclient.data[0] = 2  # source indication: pager/tool
        event.xclient.data[1] = CurrentTime
        event.xclient.data[2] = 0
        lib.XSendEvent(display, root, False,
                       SubstructureRedirectMask | SubstructureNotifyMask,
                       ctypes.byref(event))
        lib.XFlush(display)
    return 0


if __name__ == "__main__":
    sys.exit(main())