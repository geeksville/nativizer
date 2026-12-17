# Original brief (verbatim, 2026-12-17)

The first version of `PLAN.md`, kept for context; `../PLAN.md` is the
executable plan that replaced it.

> since this repo is becoming my default first playground for experimenting with 'ai assisted' ports to arm.  Id like you to start a new subproject.  
> * put all work for this subproject underneath this directory.  (plans, code, tooling, experiments)
> * start by cloning https://github.com/K1rAQu/Machlator as a submodule (so we can track it) - eventually we will hopefully send prs here
> * read that project before making this plan so you understand the particlar shape
> * in short: maclator lets you run arm based mac games on arm hardware (such as our ssh accessible odin3 dev target).
> it works amazingly well - ive already installed it on odin3 and tested many games successfully.
> 
> ## no mans sky
> 
> * one of the games that does not work is 'no mans sky'.  it is installed on odin3 and configured to run via machlator it shows only a black
> screen.
> * the machlator docs say that it prints useful logs to stdout when run so I suspect one of the first
> things to look at is what was printed
> * after reading machlator code and documentation i think you should also read https://github.com/K1rAQu/Machlator/pull/51 for
> an example of how a different game was patched to work with machlator.