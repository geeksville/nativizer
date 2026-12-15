# wine: aarch64-unix `segv_handler` double-faults when the fault arrives on a thread without a TEB

*`NtCurrentTeb()` returns NULL for a host/emulator thread, the SEH dispatch
dereferences it, and the process dies inside the signal handler — with no log line
(and `ERR_()` cannot even be used there, because wine's logging needs the TEB too).*

## Environment

| | |
| --- | --- |
| wine | Armada's Proton wine (`armada-proton 11.0-20261203-6`, FEX patches 0001–0024); `files/lib/wine/aarch64-unix/ntdll.so` |
| Host | aarch64, 4 KiB pages (ARM handheld); arm64ec + `libarm64ecfex` for x86-64 guests |
| Guest | Windows Java app (Eden Crafters, Steam appid 2570210) via Proton |
| Also seen | same offset with the stock launcher `.exe` and with a plain `jre/bin/java.exe` command line |

## Symptom

The guest process disappears with **no** trace anywhere:

* no `hs_err_pid*.log`, no JVM shutdown hook, no uncaught-exception handler;
* `JFR` with `dumponexit` produces a 0-byte file (the JVM never shuts down);
* the wrapper sees a clean end (FEX even reports `ProcessTerm status: 0`);
* a core *does* exist (`systemd-coredump`): **SIGSEGV in
  `files/lib/wine/aarch64-unix/ntdll.so+0x41c4c`**.

## Evidence

Five cores (different runs, ASLR bases differ) all fault at the **same offset**:

```
#0 = <ntdll.so base>+0x41c4c        (x5 runs, incl. the stock launcher path)
registers at the fault:  x0 = 0x0        (the value NtCurrentTeb() returned)
                         x18 = 0x711     (a *guest* value in the platform/TEB register)
                         x24 = 0xc0000005 (the guest STATUS_ACCESS_VIOLATION being dispatched)
                         pc == x30 (lr)
```

Symbol bounds and the faulting sequence (`aarch64-linux-gnu-nm -S`,
`objdump -d`):

```
0x41b20 +0x424  t segv_handler                  (0x41b20..0x41f44)
0x66020 +0x5f0  t virtual_handle_emulated_code_write   (static; not in upstream wine)

41c3c:  bl   virtual_handle_emulated_code_write   ; Armada's FEX SMC write-support patch
41c40:  cbnz w0, 41f28                            ; "handled?" -> branch away
41c44:  ldr  x22, [x19, #432]
41c48:  bl   NtCurrentTeb
41c4c:  ldr  x8, [x0, #936]                       ; <-- SIGSEGV, x0 (TEB) unusable
```

`NtCurrentTeb()` on this build compiles to `pthread_getspecific(<wine teb key>)`
(disassembly of the exported `NtCurrentTeb`), so a NULL means “this thread is not a
wine thread / its TSD is gone” — e.g. a *host* pthread created by a driver or by the
emulator, whose fault is delivered to wine's process-wide handler.

## Impact

A fault on such a thread cannot be turned into a Windows exception at all (wine has
no TEB to dispatch to), so the only two acceptable behaviours are “let the fault kill
the process with a core” or “hand the signal back to whoever owns the thread”. What
must *not* happen is a second fault inside wine's own handler, which is what occurs
today: it hides the real fault and misattributes every symptom above.

Note also that `ERR_()`/`WARN_()` cannot be used for the message: wine's own logging
faults in `__wine_dbg_header` for the same reason (verified: the handler died at
`ntdll.so+0x113a0`, inside `__wine_dbg_header`, when the message used `ERR_()`).

## Reproduction

1. Launch a Windows app that faults on a thread wine has no TEB for (in our case:
   Eden Crafters via Proton on an ARM64 handheld; the guest's fault itself comes from
   a 3rd-party driver bug, but any fault on such a thread will do).
2. Observe the process vanishing with no log; `coredumpctl list/info` shows the
   SIGSEGV at `ntdll.so+0x41c4c`.

## Suggested fix

* At the top of `segv_handler()` (and the other handlers), do not proceed with
  SEH dispatch when the TEB is unusable; instead re-raise with the default
  disposition (or chain to the previous handler) so the **original** fault becomes
  visible as a normal crash:

  ```c
  if (!NtCurrentTeb())
  {
      static const char msg[] = "wine: page fault on a thread without a TEB\n";
      struct sigaction dfl;
      write( 2, msg, sizeof(msg) - 1 );      /* not ERR_(): that needs the TEB too */
      memset( &dfl, 0, sizeof(dfl) );
      dfl.sa_handler = SIG_DFL;
      sigaction( signal, &dfl, NULL );
      raise( signal );
      return;
  }
  ```

  This is implemented as a local patch in this repo
  (`tools/wine-segv-teb-guard.py`, built with `tools/wine-patch-build.sh`) and it
  works: the message appears in the log and the process now dies with a core **at the
  real fault** instead of inside the handler.
* Separately worth reviewing: `virtual_handle_emulated_code_write()` takes
  `virtual_mutex` inside a signal handler (unsafe if the interrupted thread holds it).

## Attachments / references

* Cores, registers and disassembly: `doc/plans/eden-fex-crash.md` §15 (and §15.4).
* The guard patch + build tooling: `tools/wine-segv-teb-guard.py`,
  `tools/wine-patch-build.sh`, `tools/core-dump-map.py`.
