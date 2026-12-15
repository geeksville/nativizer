#!/usr/bin/env python3
"""Apply (or revert) the "no TEB in the signal handler" guard to wine's
aarch64-unix ntdll.

Why: on an emulated (arm64ec/FEX) guest a page fault can reach wine's SIGSEGV
handler on a thread whose wine TEB is not set up (emulator helper threads, or a
thread the emulator owns).  `segv_handler()` then runs
`ntdll_get_thread_data()` -> `NtCurrentTeb()` -> `pthread_getspecific(teb_key)`,
which returns NULL, and the first member access crashes *inside the handler* -
the process dies with no Java-level trace, no hs_err and no shutdown hooks (see
doc/plans/eden-fex-crash.md sections 15.x).  With the guard the handler notices
the missing TEB, logs the real fault (address + pc) and re-raises it with the
default disposition, so the failure becomes a normal, coredumped crash instead
of an opaque double fault.

Usage:
  tools/wine-segv-teb-guard.py [--revert] [--src PATH]

The default tree is the persistent Proton build tree
(~/armada-build/tmp/proton-build/src-wine), i.e. the source the rebuild script
compiles from.
"""
import argparse
import os
import pathlib
import sys

GUARD = """    /* A fault on a thread without a TEB (an emulator/driver helper thread, or a
     * thread the emulator owns) cannot be turned into a Windows exception: the
     * SEH dispatch below dereferences NtCurrentTeb() unconditionally, and with a
     * NULL TEB that is an instant double fault that kills the process from
     * inside this handler.  Report the real fault and re-raise it instead.
     *
     * Everything here must be TEB-free: wine's own ERR_() logging needs the TEB
     * as well (it faults inside __wine_dbg_header), so the message goes out with
     * raw write() and the detail is formatted with snprintf(). */
    if (!NtCurrentTeb())
    {
        static const char no_teb[] = "wine: page fault on a thread without a TEB\\n";
        char detail[256];
        struct sigaction default_action;
        int len;

        write( 2, no_teb, sizeof(no_teb) - 1 );
        len = snprintf( detail, sizeof(detail),
                        "wine: no-teb fault pid=%u tid=%u pc=%#lx lr=%#lx sp=%#lx addr=%#lx\\n",
                        (unsigned int)getpid(), (unsigned int)gettid(),
                        (unsigned long)PC_sig( context ), (unsigned long)LR_sig( context ),
                        (unsigned long)SP_sig( context ), (unsigned long)siginfo->si_addr );
        if (len > 0) write( 2, detail, (size_t)len );
        memset( &default_action, 0, sizeof(default_action) );
        default_action.sa_handler = SIG_DFL;
        sigaction( signal, &default_action, NULL );
        raise( signal );
        return;
    }
"""

ANCHOR = """static void segv_handler( int signal, siginfo_t *siginfo, void *sigcontext )
{
    EXCEPTION_RECORD rec = { 0 };
    ucontext_t *context = sigcontext;
"""

PATCHED = """static void segv_handler( int signal, siginfo_t *siginfo, void *sigcontext )
{
    EXCEPTION_RECORD rec = { 0 };
    ucontext_t *context = sigcontext;
"""


def main() -> int:
    default = pathlib.Path(
        os.environ.get("ARMADA_BUILD_WORK", pathlib.Path.home() / "armada-build")
    ) / "tmp" / "proton-build" / "src-wine" / "dlls" / "ntdll" / "unix" / "signal_arm64.c"
    ap = argparse.ArgumentParser()
    ap.add_argument("--revert", action="store_true", help="remove the guard again")
    ap.add_argument("--src", default=str(default), help="path to signal_arm64.c")
    args = ap.parse_args()

    path = pathlib.Path(args.src)
    if not path.is_file():
        sys.exit(f"wine-segv-teb-guard: no such file: {path}")

    text = path.read_text()
    marker = "/* A fault on a thread without a TEB"
    if args.revert:
        if marker not in text:
            print("wine-segv-teb-guard: guard not present, nothing to revert")
            return 0
        start = text.index(marker)
        end = text.index("return;\n    }\n", start) + len("return;\n    }\n")
        # also drop the blank line the patch added
        while end < len(text) and text[end] == "\n":
            end += 1
        path.write_text(text[:start] + text[end:])
        print(f"wine-segv-teb-guard: reverted in {path}")
        return 0

    if marker in text:
        print(f"wine-segv-teb-guard: already applied in {path}")
        return 0
    if ANCHOR not in text:
        sys.exit(f"wine-segv-teb-guard: anchor missing in {path} (wine changed?)")
    text = text.replace(ANCHOR, PATCHED + GUARD + "\n", 1)
    path.write_text(text)
    print(f"wine-segv-teb-guard: guard applied to {path}")
    print("  rebuild + install with: tools/wine-rebuild.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
