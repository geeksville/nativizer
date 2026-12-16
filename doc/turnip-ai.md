dear ai convert this into a better plan - proceeding from investigation to benchmarks with 
actual games.  while making the plan git clone the indicated repo so you know what we are
talking about

since this devcontainer is turning into a playground for experimenting with arm improvements:

* could you download (git clone) and read https://github.com/portaps/Gungnir.git.  in particular
the readme and https://github.com/portaps/Gungnir/blob/main/patches/0001-gungnir-0.03-alpha-adreno-830.patch
* that project is focused on making a turnip driver but used inside an arm app (though it clearly
looks mesa based)
* do you think it would be possible to build a version for regualar armada arm linux?
* armada has a place in its ui to allow letting the user pick a graphics driver for each app - id like to try
and see if such huge fps improvements are possible on armada odin 3.
* do all work related to this in a new turnip-ai subdir within this project.