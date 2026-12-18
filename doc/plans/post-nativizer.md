in our (now deprecated) nativizer experiment we learned a lot of good things and did
some working ports (in particular necesse and space haven).

however on the whole machlator is a much better approach.  but it currently only targets 'mac arm' games.
but as i realized while making project zomboid work - the arm native jvm now works in maculator.

this opens up the possibility of using machlator for a wider range of games, not just 'mac arm' ones.

in particular i'd first like to target jvm 'steam os' games such as necesse and space haven.

this would allow removing the fex emulator overhead users normally encounter when running those games on arm.

eventually we could also target mono games possibly.
we also eventually would probably want the tool to do a quick preflight looking for intel binaries
it the game and if found fail early with a clear message saying the user is better off
using the fex emulator instead.

please make this into a detailed implementation plan for how we could add a new 'steamos' ingress
to machlator - so that if machlator is set as the compatiblilty tool it would 'just work'.  
please first review what you can about prior nativizer results.

