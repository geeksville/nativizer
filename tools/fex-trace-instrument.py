#!/usr/bin/env python3
"""Add opt-in SMC tracing to a FEX source tree (nativizer investigation).

The trace is inert unless the env var is set, so the same build can be used for
normal play:

  FEX_TRACE_SMC=1        log every self-write notification, flush and dirty
  FEX_TRACE_MAX=<n>      stop logging untracked ranges after n lines (20000)
  FEX_TRACE_WATCH=a,b    always log ranges touching these addresses/pages

What it logs (through FEX's own logger, so the lines land in PROTON_LOG next to
FEX's `D <tid>` lines):

  SMC-WRITE addr: .. size: .. after: 0|1 status: ..
  SMC-FLUSH addr: .. size: ..
  SMC-DIRTY addr: .. size: ..
  Passing through exception fault: <guest fault addr> host_pc: <native pc>

usage: tools/fex-trace-instrument.py <path/to/FEX>

Edits are string replacements with anchors, so it fails loudly instead of
silently doing nothing when FEX changes. Idempotent.
"""

import pathlib
import sys

HELPER = '''
// --- nativizer investigation: opt-in SMC/write-notify tracing -------------
namespace {
struct SMCTraceConfig {
  bool Enabled {};
  uint64_t Budget {20000};
  uint64_t Emitted {};
  uint64_t Watch[4] {};
  int WatchCount {};

  static uint64_t ParseNumber(const char* Text, bool& Ok) {
    uint64_t Value {};
    Ok = false;
    if (!Text) {
      return 0;
    }
    if (Text[0] == '0' && (Text[1] == 'x' || Text[1] == 'X')) {
      Text += 2;
    }
    for (; *Text; ++Text) {
      int Digit = -1;
      if (*Text >= '0' && *Text <= '9') {
        Digit = *Text - '0';
      } else if (*Text >= 'a' && *Text <= 'f') {
        Digit = *Text - 'a' + 10;
      } else if (*Text >= 'A' && *Text <= 'F') {
        Digit = *Text - 'A' + 10;
      } else {
        break;
      }
      Value = (Value << 4) | static_cast<uint64_t>(Digit);
      Ok = true;
    }
    return Value;
  }

  SMCTraceConfig() {
    const char* Env = getenv("FEX_TRACE_SMC");
    Enabled = Env && Env[0] && !(Env[0] == '0' && Env[1] == '\\0');
    bool Ok {};
    if (const auto Value = ParseNumber(getenv("FEX_TRACE_MAX"), Ok); Ok && Value) {
      Budget = Value;
    }
    const char* Watched = getenv("FEX_TRACE_WATCH");
    while (Watched && *Watched && WatchCount < 4) {
      Watch[WatchCount] = ParseNumber(Watched, Ok);
      if (Ok) {
        ++WatchCount;
      }
      while (*Watched && *Watched != ',') {
        ++Watched;
      }
      if (!*Watched) {
        break;
      }
      ++Watched;
    }
  }

  bool TouchesWatch(uint64_t Address, uint64_t Size) const {
    const uint64_t End = Address + Size;
    for (int i = 0; i < WatchCount; ++i) {
      if (Watch[i] >= Address && Watch[i] < End) {
        return true;
      }
    }
    return false;
  }

  bool ShouldLog(uint64_t Address, uint64_t Size) {
    if (!Enabled) {
      return false;
    }
    if (TouchesWatch(Address, Size)) {
      return true;
    }
    if (Emitted >= Budget) {
      return false;
    }
    if (++Emitted == Budget) {
      LogMan::Msg::DFmt("SMC-TRACE budget {} reached, logging watched addresses only", Budget);
    }
    return true;
  }
};

SMCTraceConfig& SMCTrace() {
  static SMCTraceConfig Config;
  return Config;
}
} // namespace
/** ---------------------------------------------------------------------- **/

'''

NOTIFY_LOG = '''  if (SMCTrace().ShouldLog(reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size))) {
    LogMan::Msg::DFmt("SMC-WRITE addr: {:X} size: {:X} after: {} status: {:X}", reinterpret_cast<uint64_t>(Address),
                      static_cast<uint64_t>(Size), After ? 1 : 0, static_cast<uint32_t>(Status));
  }
'''

FLUSH_LOG = '''  if (SMCTrace().ShouldLog(reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size))) {
    LogMan::Msg::DFmt("SMC-FLUSH addr: {:X} size: {:X}", reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size));
  }
'''

DIRTY_LOG = '''  if (SMCTrace().ShouldLog(reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size))) {
    LogMan::Msg::DFmt("SMC-DIRTY addr: {:X} size: {:X}", reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size));
  }
'''

PASSTHRU_OLD = '''  if (!IsJIT && !IsDispatcherAddress(NativeContext->Pc)) {
    LogMan::Msg::DFmt("Passing through exception");
    return false;
  }
'''

PROC_TERM_OLD = '''void ProcessTerm(HANDLE Handle, BOOL After, NTSTATUS Status) {
'''

PROC_TERM_NEW = '''void ProcessTerm(HANDLE Handle, BOOL After, NTSTATUS Status) {
  if (SMCTrace().Enabled) {
    LogMan::Msg::DFmt("SMC-TERM after: {} status: {:X}", After ? 1 : 0, static_cast<uint32_t>(Status));
  }
'''

PASSTHRU_V1 = '''  if (!IsJIT && !IsDispatcherAddress(NativeContext->Pc)) {
    if (SMCTrace().Enabled) {
      const auto FaultAddress = Exception->ExceptionCode == EXCEPTION_ACCESS_VIOLATION
                                  ? static_cast<uint64_t>(Exception->ExceptionInformation[1])
                                  : uint64_t {0};
      LogMan::Msg::DFmt("Passing through exception fault: {:X} host_pc: {:X}", FaultAddress,
                        static_cast<uint64_t>(NativeContext->Pc));
    } else {
      LogMan::Msg::DFmt("Passing through exception");
    }
    return false;
  }
'''

PASSTHRU_NEW = '''  if (!IsJIT && !IsDispatcherAddress(NativeContext->Pc)) {
    if (SMCTrace().Enabled) {
      const auto FaultAddress = Exception->ExceptionCode == EXCEPTION_ACCESS_VIOLATION
                                  ? static_cast<uint64_t>(Exception->ExceptionInformation[1])
                                  : uint64_t {0};
      const auto GuestRip = CTX ? CTX->RestoreRIPFromHostPC(Thread, NativeContext->Pc) : uint64_t {0};
      auto& State = Thread->CurrentFrame->State;
      LogMan::Msg::DFmt("Passing through exception fault: {:X} host_pc: {:X} guest_rip: {:X}", FaultAddress,
                        static_cast<uint64_t>(NativeContext->Pc), GuestRip);
      LogMan::Msg::DFmt("SMC-GUEST rax: {:X} rbx: {:X} rcx: {:X} rdx: {:X} rsi: {:X} rdi: {:X} r11: {:X} rsp: {:X}",
                        State.gregs[FEXCore::X86State::REG_RAX], State.gregs[FEXCore::X86State::REG_RBX],
                        State.gregs[FEXCore::X86State::REG_RCX], State.gregs[FEXCore::X86State::REG_RDX],
                        State.gregs[FEXCore::X86State::REG_RSI], State.gregs[FEXCore::X86State::REG_RDI],
                        State.gregs[FEXCore::X86State::REG_R11], State.gregs[FEXCore::X86State::REG_RSP]);
      if (GuestRip >= 0x10000) {
        const auto* Bytes = reinterpret_cast<const uint8_t*>(GuestRip);
        LogMan::Msg::DFmt("SMC-GUESTBYTES {:02X} {:02X} {:02X} {:02X} {:02X} {:02X} {:02X} {:02X}"
                          " {:02X} {:02X} {:02X} {:02X} {:02X} {:02X} {:02X} {:02X}",
                          Bytes[0], Bytes[1], Bytes[2], Bytes[3], Bytes[4], Bytes[5], Bytes[6], Bytes[7], Bytes[8],
                          Bytes[9], Bytes[10], Bytes[11], Bytes[12], Bytes[13], Bytes[14], Bytes[15]);
      }
    } else {
      LogMan::Msg::DFmt("Passing through exception");
    }
    return false;
  }
'''


def replace_once(text, old, new, what):
    if old not in text:
        sys.exit(f"fex-trace-instrument: anchor missing ({what}); FEX changed upstream?")
    return text.replace(old, new, 1)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__.splitlines()[0])
    root = pathlib.Path(sys.argv[1])
    module = root / "Source/Windows/ARM64EC/Module.cpp"
    if not module.is_file():
        sys.exit(f"fex-trace-instrument: no {module}")
    text = module.read_text()
    changed = False

    if "SMC-TRACE" not in text:
        text = replace_once(text, "#include <ntstatus.h>\n", "#include <ntstatus.h>\n#include <cstdlib>\n", "cstdlib")
        text = replace_once(
            text,
            "namespace Exception {\nclass ECSyscallHandler;\n}\n",
            "namespace Exception {\nclass ECSyscallHandler;\n}\n" + HELPER,
            "helper insertion point",
        )
        text = replace_once(
            text,
            "void BTCpu64NotifyMemoryWrite(void* Address, SIZE_T Size, BOOL After, NTSTATUS Status) {\n",
            "void BTCpu64NotifyMemoryWrite(void* Address, SIZE_T Size, BOOL After, NTSTATUS Status) {\n" + NOTIFY_LOG,
            "NotifyMemoryWrite",
        )
        text = replace_once(
            text,
            "void BTCpu64FlushInstructionCache(const void* Address, SIZE_T Size) {\n",
            "void BTCpu64FlushInstructionCache(const void* Address, SIZE_T Size) {\n" + FLUSH_LOG,
            "FlushInstructionCache",
        )
        text = replace_once(
            text,
            "void BTCpu64NotifyMemoryDirty(void* Address, SIZE_T Size) {\n",
            "void BTCpu64NotifyMemoryDirty(void* Address, SIZE_T Size) {\n" + DIRTY_LOG,
            "NotifyMemoryDirty",
        )
        text = replace_once(text, PASSTHRU_OLD, PASSTHRU_NEW, "pass-through exception")
        changed = True
    elif "SMC-GUEST" not in text:
        # v1 trace -> add the guest register/opcode dump.
        text = replace_once(text, PASSTHRU_V1, PASSTHRU_NEW, "upgrade pass-through (guest dump)")
        changed = True

    # The exit hook is the one that separates "the game quit" from "FEX/wine
    # killed it", so it is applied to every generation of the trace.
    if "SMC-TERM" not in text:
        text = replace_once(text, PROC_TERM_OLD, PROC_TERM_NEW, "ProcessTerm")
        changed = True

    if not changed:
        print(f"fex-trace-instrument: already instrumented: {module}")
        return 0
    module.write_text(text)
    print(f"fex-trace-instrument: instrumented {module}")
    return 0


if __name__ == "__main__":
    sys.exit(main())