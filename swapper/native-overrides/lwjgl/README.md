# LWJGL ARM64 natives — licensing

`3.4.1/linux-arm64/` holds the LWJGL native libraries fetched from Maven
Central by `bin/fetch-lwjgl-arm64.sh` (or `bin/fetch-payloads.sh`, which also
writes versioned bundles under `swapper/payloads/lwjgl/`). The `.so` files are
git-ignored; only this README is tracked.

| File | Component | License | Copyright / notes |
| --- | --- | --- | --- |
| `liblwjgl.so` | LWJGL core JNI binding, with libffi statically linked | **BSD 3-Clause** (LWJGL), **MIT** (libffi) | LWJGL: Copyright 2012-present Lightweight Java Game Library. libffi: Copyright 1996-2026 Anthony Green, Red Hat, Inc and others. |
| `liblwjgl_opengl.so` | LWJGL OpenGL bindings | **BSD 3-Clause** | Generated binding code, included in LWJGL. |
| `liblwjgl_stb.so` | LWJGL stb bindings + stb | **BSD 3-Clause** (binding), **public domain or MIT** (stb) | stb: Copyright 2017 Sean Barrett; dual-licensed. |
| `libglfw.so` | GLFW | **zlib license** | Copyright (c) 2002-2006 Marcus Geelnard; (c) 2006-2019 Camilla Löwy. |
| `libopenal.so` | OpenAL Soft (1.25.1) | **LGPL-2.0-or-later** (GNU Library GPL v2 or later) | Copyright 1999-2007 by authors, OpenAL Soft project. |

Redistribution notes:

* **LWJGL** (BSD-3): keep the copyright notice, the conditions and the
  disclaimer; do not use the LWJGL name to endorse or promote a derived
  product.
* **GLFW** (zlib): keep the notice; altered source versions must be marked as
  such (the binaries staged here are unmodified).
* **OpenAL Soft** (LGPL-2.0-or-later): dynamically linked use from other code
  is allowed; if `libopenal.so` is redistributed, ship the LGPL-2.0 text and
  make the corresponding OpenAL Soft source available (upstream:
  <https://github.com/kcat/openal-soft>).
* **stb** (public domain / MIT): no attribution required under the public
  domain option; keep the MIT notice if that option is chosen.
* **libffi** (MIT): the copyright and permission notice must accompany
  `liblwjgl.so`.

Sources: `LICENSE.md` in <https://github.com/LWJGL/lwjgl3>, `LICENSE.md` in
<https://github.com/glfw/glfw>, `COPYING` and the source headers in
<https://github.com/kcat/openal-soft>, `LICENSE` in
<https://github.com/nothings/stb> and `LICENSE` in
<https://github.com/libffi/libffi>.

These are runtime libraries, not game content. This summary is not legal
advice; the upstream license files are authoritative.
