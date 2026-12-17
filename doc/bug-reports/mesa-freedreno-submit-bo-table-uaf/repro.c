/*
 * Stress test for the freedreno threaded-context submit/ring use-after-free.
 *
 * Companion to doc/bug-reports/mesa-freedreno-submit-bo-table-uaf.md; the shape below comes from
 * rob-response.md and from what the captured stacks actually show.
 *
 * WHY IT WAS REWRITTEN (v3).  v2 used one app thread per job with a mutex *and* a glXMakeCurrent
 * handoff around every section.  That was wrong three ways:
 *
 *  1. The stacks do not show two *app* threads; they show ONE app thread and the tc worker.  The worker
 *     is both the victim and the killer:
 *       use : loader_dri3_swap_buffers_msc() -> dri_flush() -> tc_flush() -> _tc_sync()
 *             -> tc_batch_execute() -> fd_draw_vbo() -> fd_batch_resource_read_slowpath()
 *             -> fd_ringbuffer_sp_attach_bo_nonobj() -> check_append_bo(submit->bo_table)
 *       free: (same worker, inside a blit it is executing)
 *             ... fd_batch_flush() <- fd_blit() <- tc_batch_execute()
 *             -> fd_submit_sp_flush() -> flush_deferred_submits() -> flush_submit_list()
 *             -> fd_submit_del() -> fd_submit_sp_destroy()
 *     So: one app thread, no app-side synchronisation, and work that makes the *worker* run a blit which
 *     cascades into flushing/freeing submits.
 *  2. A glXMakeCurrent handoff per section forces a sync at every switch, so recorded work never
 *     survives a switch - the interleaving above becomes impossible by construction.
 *  3. The work was far too small.  check_append_bo() only reaches the faulting
 *     _mesa_hash_table_search_pre_hashed() when a BO's cached index (`bo->idx`) is stale *for this
 *     submit*, i.e. when a submit touches many distinct BOs.  A loop touching three BOs takes the fast
 *     path forever, so the function that faults is barely executed - no timing tweak can fix that.
 *
 * v3 therefore: ONE app thread, no app-side sync, a scene-like frame that makes submits big
 * (--objects distinct textures AND buffers; every draw *samples* a distinct texture so the
 * resource-read path fires), plus exactly the work the worker turns into a flush cascade
 * (--mipmaps, --blits, --texsub, and render-target churn whose deletion is delayed so the retired
 * target's batch is still referenced when it is destroyed).
 *
 * Honest limit: this cannot prove the fault site is reached - the fast/slow split inside
 * check_append_bo() is driver-side and wants the instrumented build (see the bundle README).  What it
 * does is make the workload plausible instead of pathological.
 *
 * SPDX-License-Identifier: MIT
 */

#define GL_GLEXT_PROTOTYPES
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <GL/glx.h>
#include <GL/glext.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define glGenFramebuffers          glGenFramebuffersEXT
#define glBindFramebuffer          glBindFramebufferEXT
#define glDeleteFramebuffers       glDeleteFramebuffersEXT
#define glFramebufferTexture2D     glFramebufferTexture2DEXT
#define glBlitFramebuffer          glBlitFramebufferEXT
#define glGenRenderbuffers         glGenRenderbuffersEXT
#define glDeleteRenderbuffers      glDeleteRenderbuffersEXT
#define glRenderbufferStorage      glRenderbufferStorageEXT
#define glFramebufferRenderbuffer  glFramebufferRenderbufferEXT

#define MAX_OBJECTS 4096
#define MAX_SLOTS   256
static int g_tex_size = 64;   /* texture size; set with --tex-size */

/* Workload shape.  Defaults are chosen to make submits wide (many distinct BOs) and to give the worker
 * blit work; see the header comment. */
static int g_seconds = 60;
static int g_objects = 256;  /* distinct textures + buffers sampled by the draws */
static int g_draws   = 128;  /* draws per frame; each samples a distinct texture */
static int g_slots   = 32;   /* render-target pool */
static int g_churn   = 8;    /* render targets created+destroyed per frame */
static int g_blits   = 4;    /* glBlitFramebuffer per frame: what the worker turns into
                              * fd_blit -> batch flush -> submit free */
static int g_texsub  = 8;    /* glTexSubImage2D per frame */
static int g_mipmaps = 4;    /* glGenerateMipmap per frame (driver-internal blit) */
static int g_finish_every;
static int g_flushes = 8;     /* glFlush() calls per frame: hand the batch over WITHOUT waiting */
static int g_destroy_used;    /* delete the render target drawn into this frame, before the swap */
static int g_slot_size = 256; /* render-target size: the objects whose batches get torn down */
static int g_vsync = 1;       /* 1 keeps vsync; --no-vsync turns it off (deep worker backlog) */
static int g_fences = 0;       /* glFenceSync objects created per frame (issue #17138 shape) */
static int g_fence_waits = 1;  /* 1 = wait on some of them (timeout 0, then 1 ms) */
static int g_empty_flush = 0;  /* glFlush()+glFinish() cycles with no commands recorded */
static int g_fullscreen;
static int g_pbuffer;
static int g_no_swap;
static int g_width = 640;
static int g_height = 480;

static Display *dpy;
static Window win;
static GLXContext ctx;
static GLXDrawable drawable;
static GLXFBConfig fbc;
static GLuint prog;
static GLint u_tex;
static unsigned char *pixels;
static unsigned char *slot_pixels;

/* A scene resource: a texture plus its own small buffer (two BOs per resource). */
struct res {
   GLuint tex, buf;
};

/* A render target.  Slots are reused by index, so the delete below hits a target that was drawn into a
 * few frames earlier - one whose batch/submit the worker may still reference. */
struct slot {
   GLuint fbo, tex;
   unsigned long age;
};

static struct res pool[MAX_OBJECTS];
static struct slot slots_[MAX_SLOTS];

static unsigned long n_frames, n_draws, n_texsubs, n_blits, n_mipmaps, n_churned;
static unsigned long n_fences, n_fence_waits, n_empty_flushes;

static double now_ms(void)
{
   struct timespec ts;

   clock_gettime(CLOCK_MONOTONIC, &ts);
   return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}

static void report_driver_mapping(void)
{
   static char seen[8][512];
   int nseen = 0, i;
   FILE *f = fopen("/proc/self/maps", "r");
   char line[512];

   if (!f)
      return;
   while (fgets(line, sizeof(line), f)) {
      char *p = strchr(line, '/');
      char *nl, *base;
      int dup = 0;

      if (!p)
         continue;
      nl = strchr(p, '\n');
      if (nl)
         *nl = 0;
      base = strrchr(p, '/');
      base = base ? base + 1 : p;
      if (!strstr(base, "gallium") && !strstr(base, "libGL") &&
          !strstr(base, "libGLX") && !strstr(base, "libEGL"))
         continue;
      for (i = 0; i < nseen; i++)
         if (!strcmp(seen[i], p))
            dup = 1;
      if (dup)
         continue;
      if (nseen < (int)(sizeof(seen) / sizeof(seen[0])))
         snprintf(seen[nseen++], sizeof(seen[0]), "%s", p);
   }
   fclose(f);
   for (i = 0; i < nseen; i++)
      fprintf(stderr, "[repro] mapped: %s\n", seen[i]);
}

static const char *VS =
   "#version 120\n"
   "attribute vec2 pos;\n"
   "void main() { gl_Position = vec4(pos, 0.0, 1.0); }\n";
/* The fragment shader *samples* the bound texture on purpose: that makes the texture a real read
 * dependency of the draw, i.e. what drives fd_batch_resource_read_slowpath() ->
 * fd_ringbuffer_sp_attach_bo_nonobj() -> check_append_bo(submit->bo_table) - the faulting path. */
static const char *FS =
   "#version 120\n"
   "uniform sampler2D s;\n"
   "void main() { gl_FragColor = texture2D(s, vec2(0.5, 0.5)) * vec4(0.2, 0.4, 0.6, 1.0); }\n";

static GLuint compile_shader(GLenum type, const char *src)
{
   GLuint s = glCreateShader(type);
   GLint ok = 0;
   char log[1024];

   glShaderSource(s, 1, &src, NULL);
   glCompileShader(s);
   glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
   if (!ok) {
      glGetShaderInfoLog(s, sizeof(log), NULL, log);
      fprintf(stderr, "[repro] shader compile failed: %s\n", log);
   }
   return s;
}

static GLuint make_program(void)
{
   GLuint vs = compile_shader(GL_VERTEX_SHADER, VS);
   GLuint fs = compile_shader(GL_FRAGMENT_SHADER, FS);
   GLuint p = glCreateProgram();
   GLint ok = 0;
   char log[1024];

   glAttachShader(p, vs);
   glAttachShader(p, fs);
   glBindAttribLocation(p, 0, "pos");
   glLinkProgram(p);
   glGetProgramiv(p, GL_LINK_STATUS, &ok);
   if (!ok) {
      glGetProgramInfoLog(p, sizeof(log), NULL, log);
      fprintf(stderr, "[repro] program link failed: %s\n", log);
   }
   glDeleteShader(vs);
   glDeleteShader(fs);
   return p;
}

/* ---- GLX bring-up (one context, one app thread) ---- */

static int init_glx(void)
{
   static const int vis_attr[] = {
      GLX_DRAWABLE_TYPE, GLX_WINDOW_BIT | GLX_PBUFFER_BIT,
      GLX_RENDER_TYPE, GLX_RGBA_BIT,
      GLX_DOUBLEBUFFER, True,
      GLX_RED_SIZE, 8, GLX_GREEN_SIZE, 8, GLX_BLUE_SIZE, 8, GLX_ALPHA_SIZE, 8,
      GLX_DEPTH_SIZE, 24,
      None
   };
   XVisualInfo *vi;
   XSetWindowAttributes swa;
   GLXFBConfig *fbcs = NULL;
   const char *disp_name = getenv("DISPLAY");
   int major = 0, minor = 0, n = 0;

   dpy = XOpenDisplay(NULL);
   if (!dpy) {
      fprintf(stderr, "[repro] cannot open X display '%s' - use --pbuffer, or set DISPLAY\n",
              disp_name ? disp_name : "(unset)");
      return -1;
   }
   if (!glXQueryVersion(dpy, &major, &minor) || major < 1) {
      fprintf(stderr, "[repro] no GLX on this display\n");
      return -1;
   }
   fbcs = glXChooseFBConfig(dpy, DefaultScreen(dpy), vis_attr, &n);
   if (!fbcs || n < 1) {
      fprintf(stderr, "[repro] no matching GLXFBConfig\n");
      return -1;
   }
   fbc = fbcs[0];
   vi = glXGetVisualFromFBConfig(dpy, fbc);
   if (!vi) {
      fprintf(stderr, "[repro] glXGetVisualFromFBConfig failed\n");
      return -1;
   }

   if (g_pbuffer) {
      const int pb_attr[] = { GLX_PBUFFER_WIDTH, g_width, GLX_PBUFFER_HEIGHT, g_height, None };
      drawable = glXCreatePbuffer(dpy, fbc, pb_attr);
      if (!drawable) {
         fprintf(stderr, "[repro] glXCreatePbuffer failed\n");
         return -1;
      }
   } else {
      swa.colormap = XCreateColormap(dpy, RootWindow(dpy, vi->screen), vi->visual, AllocNone);
      swa.event_mask = ExposureMask | StructureNotifyMask;
      win = XCreateWindow(dpy, RootWindow(dpy, vi->screen), 0, 0,
                          (unsigned)(g_fullscreen ? DisplayWidth(dpy, vi->screen) : g_width),
                          (unsigned)(g_fullscreen ? DisplayHeight(dpy, vi->screen) : g_height),
                          0, vi->depth, InputOutput, vi->visual, CWColormap | CWEventMask, &swa);
      if (!win) {
         fprintf(stderr, "[repro] XCreateWindow failed\n");
         return -1;
      }
      XStoreName(dpy, win, "freedreno tc repro");
      XMapWindow(dpy, win);
      XFlush(dpy);
      if (g_fullscreen) {
         /* gamescope only treats a window as a game (and direct-scans it) when it is fullscreen.
          * Deliberately no XSetInputFocus(): gamescope's WM holds the window unmapped until it has
          * decided, so that call fails with BadMatch and used to kill us before GL init. */
         Atom wm_state = XInternAtom(dpy, "_NET_WM_STATE", False);
         Atom wm_fs = XInternAtom(dpy, "_NET_WM_STATE_FULLSCREEN", False);
         XEvent ev;

         memset(&ev, 0, sizeof(ev));
         ev.xclient.type = ClientMessage;
         ev.xclient.window = win;
         ev.xclient.message_type = wm_state;
         ev.xclient.format = 32;
         ev.xclient.data.l[0] = 1; /* _NET_WM_STATE_ADD */
         ev.xclient.data.l[1] = (long)wm_fs;
         XSendEvent(dpy, DefaultRootWindow(dpy), False,
                    SubstructureRedirectMask | SubstructureNotifyMask, &ev);
         XRaiseWindow(dpy, win);
         XFlush(dpy);
         fprintf(stderr, "[repro] requested fullscreen %dx%d\n",
                 DisplayWidth(dpy, vi->screen), DisplayHeight(dpy, vi->screen));
      }
      drawable = glXCreateWindow(dpy, fbc, win, NULL);
      if (!drawable) {
         fprintf(stderr, "[repro] glXCreateWindow failed\n");
         return -1;
      }
   }

   ctx = glXCreateNewContext(dpy, fbc, GLX_RGBA_TYPE, NULL, True);
   if (!ctx) {
      fprintf(stderr, "[repro] glXCreateNewContext failed\n");
      return -1;
   }
   /* ONE app thread: the context stays current here for the whole run, which is what the game does.
    * (v2 handed it between threads with a glXMakeCurrent per section, forcing a sync at every switch
    * and making the race impossible by construction.) */
   if (!glXMakeCurrent(dpy, drawable, ctx)) {
      fprintf(stderr, "[repro] glXMakeCurrent failed\n");
      return -1;
   }
   {
      /* With vsync on, the swap blocks and _tc_sync() drains the worker, so it is never behind.
       * With it off the app can hand work over faster than the worker drains it, which is the
       * overlap the crash needs. */
      typedef void (*PFNSWAPINT)(Display *, GLXDrawable, int);
      PFNSWAPINT si = (PFNSWAPINT)glXGetProcAddressARB((const GLubyte *)"glXSwapIntervalEXT");

      if (si) {
         si(dpy, drawable, g_vsync ? 1 : 0);
         fprintf(stderr, "[repro] swap interval -> %d (glXSwapIntervalEXT)\n", g_vsync ? 1 : 0);
      } else {
         fprintf(stderr, "[repro] glXSwapIntervalEXT unavailable; set vblank_mode=0 in the environment\n");
      }
   }

   fprintf(stderr, "[repro] display=%s GLX=%d.%d surface=%s\n", disp_name ? disp_name : "(null)",
           major, minor, g_pbuffer ? "pbuffer" : "window");
   fprintf(stderr, "[repro] GL_VENDOR=%s\n[repro] GL_RENDERER=%s\n[repro] GL_VERSION=%s\n",
           (const char *)glGetString(GL_VENDOR), (const char *)glGetString(GL_RENDERER),
           (const char *)glGetString(GL_VERSION));
   return 0;
}

/* ---- workload ---- */

/* The EXT spellings are the ones every glext.h declares (see the aliases at the top of the file). */
#ifndef glGenerateMipmap
#define glGenerateMipmap glGenerateMipmapEXT
#endif

static int setup(void)
{
   unsigned i;

   prog = make_program();
   if (!prog)
      return -1;
   glUseProgram(prog);
   u_tex = glGetUniformLocation(prog, "s");
   glUniform1i(u_tex, 0);
   glActiveTexture(GL_TEXTURE0);

   pixels = malloc((size_t)g_tex_size * g_tex_size * 4);
   if (!pixels)
      return -1;
   for (i = 0; i < (unsigned)(g_tex_size * g_tex_size * 4); i++)
      pixels[i] = (unsigned char)(i * 7u);

   slot_pixels = malloc((size_t)g_slot_size * g_slot_size * 4);
   if (!slot_pixels)
      return -1;
   for (i = 0; i < (unsigned)(g_slot_size * g_slot_size * 4); i++)
      slot_pixels[i] = (unsigned char)(i * 3u + 1u);

   for (i = 0; i < (unsigned)g_objects; i++) {
      glGenTextures(1, &pool[i].tex);
      glBindTexture(GL_TEXTURE_2D, pool[i].tex);
      glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER,
                      g_mipmaps ? GL_LINEAR_MIPMAP_LINEAR : GL_LINEAR);
      glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
      glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, g_slot_size, g_slot_size, 0, GL_RGBA,
                   GL_UNSIGNED_BYTE, slot_pixels);
      if (g_mipmaps)
         glGenerateMipmap(GL_TEXTURE_2D);

      /* one buffer per resource: more distinct BOs per submit, and something to stream into */
      glGenBuffers(1, &pool[i].buf);
      glBindBuffer(GL_ARRAY_BUFFER, pool[i].buf);
      glBufferData(GL_ARRAY_BUFFER, 24, pixels, GL_STREAM_DRAW);
   }
   glEnableVertexAttribArray(0);
   glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
   glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
   return 0;
}

/* Render-target churn.  Slots are reused by index, so the delete lands on a target that was drawn into
 * a few frames ago - one whose batch/submit the worker may still reference.  That is the
 * __fd_batch_destroy_locked() -> cleanup_submit() -> fd_submit_del() side of the race. */
static void churn_targets(unsigned long n)
{
   int i;

   for (i = 0; i < g_churn; i++) {
      struct slot *s = &slots_[(unsigned)(n * (unsigned)g_churn + (unsigned)i) % (unsigned)g_slots];

      if (s->fbo) {
         glBindFramebuffer(GL_FRAMEBUFFER, 0);
         glDeleteFramebuffers(1, &s->fbo);
         s->fbo = 0;
      }
      if (s->tex) {
         glDeleteTextures(1, &s->tex);
         s->tex = 0;
      }
      glGenTextures(1, &s->tex);
      glBindTexture(GL_TEXTURE_2D, s->tex);
      glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, g_tex_size, g_tex_size, 0, GL_RGBA,
                   GL_UNSIGNED_BYTE, pixels);
      glGenFramebuffers(1, &s->fbo);
      glBindFramebuffer(GL_FRAMEBUFFER, s->fbo);
      glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, s->tex, 0);
      s->age = n;
      n_churned++;
   }
}

static void one_frame(unsigned long n)
{
   static const float verts[6] = { -1.0f, -1.0f, 3.0f, -1.0f, -1.0f, 3.0f };
   unsigned dw = 0, dh = 0;
   int i;

   glXQueryDrawable(dpy, drawable, GLX_WIDTH, &dw);
   glXQueryDrawable(dpy, drawable, GLX_HEIGHT, &dh);
   if (!dw || !dh) {
      dw = (unsigned)g_width;
      dh = (unsigned)g_height;
   }

   churn_targets(n);

   /* texture updates: upload churn, i.e. BO writes */
   for (i = 0; i < g_texsub; i++) {
      struct res *r = &pool[(n * 13u + (unsigned)i) % (unsigned)g_objects];

      glBindTexture(GL_TEXTURE_2D, r->tex);
      glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, g_tex_size, g_tex_size, GL_RGBA,
                      GL_UNSIGNED_BYTE, pixels);
      n_texsubs++;
   }

   /* mipmap generation: a driver-internal blit, which is what the worker turns into
    * fd_blit -> fd_batch_flush -> fd_submit_sp_flush -> flush_submit_list -> fd_submit_del */
   for (i = 0; i < g_mipmaps; i++) {
      struct res *r = &pool[(n * 7u + (unsigned)i * 5u) % (unsigned)g_objects];

      glBindTexture(GL_TEXTURE_2D, r->tex);
      glGenerateMipmap(GL_TEXTURE_2D);
      n_mipmaps++;
   }

   /* blits between render targets: the fd_blit the worker executes */
   for (i = 0; i < g_blits && i + 1 < g_slots; i++) {
      struct slot *a = &slots_[(unsigned)(n + (unsigned)i) % (unsigned)g_slots];
      struct slot *b = &slots_[(unsigned)(n + (unsigned)i + 1u) % (unsigned)g_slots];

      if (!a->fbo || !b->fbo)
         continue;
      glBindFramebuffer(GL_READ_FRAMEBUFFER, a->fbo);
      glBindFramebuffer(GL_DRAW_FRAMEBUFFER, b->fbo);
      glBlitFramebuffer(0, 0, g_slot_size, g_slot_size, 0, 0, g_slot_size, g_slot_size,
                        GL_COLOR_BUFFER_BIT, GL_NEAREST);
      n_blits++;
   }

   glUseProgram(prog);
   glUniform1i(u_tex, 0);
   glActiveTexture(GL_TEXTURE0);

   /* draws: each samples a *distinct* texture and streams into that resource's own buffer, so a submit
    * touches hundreds of distinct BOs - which is what makes check_append_bo() take the hash path, the
    * path that faults. */
   for (i = 0; i < g_draws; i++) {
      struct res *r = &pool[(n * (unsigned)g_draws + (unsigned)i) % (unsigned)g_objects];
      struct slot *s = &slots_[(unsigned)(n + (unsigned)i) % (unsigned)g_slots];
      GLuint target = ((unsigned)i % 5u == 0u) ? 0u : s->fbo;

      glBindFramebuffer(GL_FRAMEBUFFER, target);
      glViewport(0, 0, target ? g_slot_size : (GLsizei)dw, target ? g_slot_size : (GLsizei)dh);
      glBindTexture(GL_TEXTURE_2D, r->tex);
      glBindBuffer(GL_ARRAY_BUFFER, r->buf);
      glBufferData(GL_ARRAY_BUFFER, sizeof(verts), verts, GL_STREAM_DRAW);
      glEnableVertexAttribArray(0);
      glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
      glDrawArrays(GL_TRIANGLES, 0, 3);
      n_draws++;

      /* Hand this batch to the worker WITHOUT waiting (_tc_sync is not involved), so the app keeps
       * allocating new batches while the worker is still executing older ones. */
      if (g_flushes > 0 && (i % (g_draws / g_flushes + 1)) == 0)
         glFlush();
   }

   /* The ordering the crash stacks show: a batch is handed to the worker (flush), and then the
    * render target that batch drew into is destroyed - so its submit is torn down while the flush
    * that references it is still in flight. */
   if (g_destroy_used) {
      struct slot *s = &slots_[(unsigned)(n % (unsigned)g_slots)];

      glFlush();
      if (s->fbo) {
         glBindFramebuffer(GL_FRAMEBUFFER, 0);
         glDeleteFramebuffers(1, &s->fbo);
         s->fbo = 0;
      }
      if (s->tex) {
         glDeleteTextures(1, &s->tex);
         s->tex = 0;
      }
      n_churned++;
   }

   /* Fence churn and waits: the shape of mesa#17138 (a fence wait that finds its pipe fence NULL).
    * Some sync objects are waited on immediately, some are deleted without ever being waited on, and
    * they are created while the batch/submit churn above runs - i.e. while submits (and whatever else
    * lives in that heap) are being destroyed. */
   for (i = 0; i < g_fences; i++) {
      GLsync s = glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);

      if (!s)
         continue;
      n_fences++;
      if (g_fence_waits && ((unsigned)i % 2u) == 0u) {
         glClientWaitSync(s, 0, 0);                                  /* timeout 0 */
         glClientWaitSync(s, GL_SYNC_FLUSH_COMMANDS_BIT, 1000000);    /* 1 ms */
         n_fence_waits += 2;
      }
      if (((unsigned)i % 4u) == 0u)
         glDeleteSync(s);
   }

   /* Flush + finish with nothing newly recorded: the "batch flush that submits nothing" case. */
   for (i = 0; i < g_empty_flush; i++) {
      glFlush();
      glFinish();
      n_empty_flushes++;
   }

   if (g_finish_every && (n % (unsigned)g_finish_every) == 0)
      glFinish();

   if (!g_no_swap)
      glXSwapBuffers(dpy, drawable); /* loader_dri3_swap_buffers_msc() - the use side */
   n_frames++;
}

/* ---- driver ---- */

static void usage(const char *argv0)
{
   fprintf(stderr,
           "usage: %s [--seconds N] [--objects N] [--draws N] [--tex-size N] [--slots N] [--churn N]\n"
           "          [--blits N] [--texsub N] [--mipmaps N] [--slot-size N] [--flushes-per-frame N]\n"
           "          [--destroy-just-used] [--no-vsync] [--finish-every N]\n"
           "          [--fences N] [--no-fence-waits] [--empty-flush N]\n"
           "          [--fullscreen] [--pbuffer] [--no-swap] [--width N] [--height N]\n\n"
           "  one app thread (the game's shape: the other side of the race is the tc worker), no\n"
           "  app-side synchronisation, a scene-like frame.  Defaults: objects=256 draws=128\n"
           "  slots=32 churn=8 blits=4 texsub=8 mipmaps=4\n", argv0);
}

int main(int argc, char **argv)
{
   double t0, next_report, deadline;
   unsigned long n;
   int i;

   for (i = 1; i < argc; i++) {
      if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
         g_seconds = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--objects") && i + 1 < argc)
         g_objects = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--tex-size") && i + 1 < argc)
         g_tex_size = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--draws") && i + 1 < argc)
         g_draws = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--slots") && i + 1 < argc)
         g_slots = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--churn") && i + 1 < argc)
         g_churn = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--blits") && i + 1 < argc)
         g_blits = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--texsub") && i + 1 < argc)
         g_texsub = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--mipmaps") && i + 1 < argc)
         g_mipmaps = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--slot-size") && i + 1 < argc)
         g_slot_size = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--flushes-per-frame") && i + 1 < argc)
         g_flushes = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--destroy-just-used"))
         g_destroy_used = 1;
      else if (!strcmp(argv[i], "--no-vsync"))
         g_vsync = 0;
      else if (!strcmp(argv[i], "--fences") && i + 1 < argc)
         g_fences = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--no-fence-waits"))
         g_fence_waits = 0;
      else if (!strcmp(argv[i], "--empty-flush") && i + 1 < argc)
         g_empty_flush = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--finish-every") && i + 1 < argc)
         g_finish_every = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--width") && i + 1 < argc)
         g_width = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--height") && i + 1 < argc)
         g_height = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--fullscreen"))
         g_fullscreen = 1;
      else if (!strcmp(argv[i], "--pbuffer"))
         g_pbuffer = 1;
      else if (!strcmp(argv[i], "--no-swap"))
         g_no_swap = 1;
      else if (!strcmp(argv[i], "--help")) {
         usage(argv[0]);
         return 0;
      } else {
         /* When this binary stands in for a game via a Steam launch, Steam appends the real game
          * command line after ours: ignore what we do not recognise instead of exiting. */
         fprintf(stderr, "[repro] ignoring unrecognised argument: %s\n", argv[i]);
      }
   }
   if (g_tex_size < 1)
      g_tex_size = 1;
   if (g_tex_size > 1024)
      g_tex_size = 1024;
   if (g_objects < 1)
      g_objects = 1;
   if (g_objects > MAX_OBJECTS)
      g_objects = MAX_OBJECTS;
   if (g_draws < 0)
      g_draws = 0;
   if (g_slots < 2)
      g_slots = 2;
   if (g_slots > MAX_SLOTS)
      g_slots = MAX_SLOTS;
   if (g_churn < 0)
      g_churn = 0;
   if (g_churn > g_slots)
      g_churn = g_slots;
   if (g_slot_size < 4)
      g_slot_size = 4;
   if (g_slot_size > 2048)
      g_slot_size = 2048;
   if (g_flushes < 0)
      g_flushes = 0;
   if (g_fences < 0)
      g_fences = 0;
   if (g_fences > 4096)
      g_fences = 4096;
   if (g_empty_flush < 0)
      g_empty_flush = 0;

   fprintf(stderr, "[repro] seconds=%d objects=%d draws/frame=%d slots=%d churn/frame=%d "
                   "blits/frame=%d texsub/frame=%d mipmaps/frame=%d finish_every=%d swap=%d\n",
           g_seconds, g_objects, g_draws, g_slots, g_churn, g_blits, g_texsub, g_mipmaps,
           g_finish_every, !g_no_swap);
   fprintf(stderr, "[repro] approx distinct-BO touches per frame: %d (draws*sampled texture + stream "
                   "buffers + uploads + mipmap blits + churn)\n",
           g_draws * 2 + g_texsub + g_mipmaps * 2 + g_blits * 2 + g_churn * 2);
   fprintf(stderr, "[repro] slot_size=%d flushes/frame=%d destroy_just_used=%d vsync=%d\n",
           g_slot_size, g_flushes, g_destroy_used, g_vsync);
   fprintf(stderr, "[repro] fences/frame=%d fence_waits=%d empty_flush/frame=%d\n",
           g_fences, g_fence_waits, g_empty_flush);
   if (!getenv("MESA_GLTHREAD") && !getenv("GALLIUM_THREAD"))
      fprintf(stderr, "[repro] note: the bug needs the threaded context - run with "
                      "MESA_GLTHREAD=true GALLIUM_THREAD=1\n");

   if (init_glx())
      return 1;
   report_driver_mapping();
   if (setup())
      return 1;

   t0 = now_ms();
   deadline = g_seconds > 0 ? t0 + g_seconds * 1000.0 : 0.0;
   next_report = 10000.0;

   for (n = 0; deadline == 0.0 || now_ms() < deadline; n++) {
      one_frame(n);
      if (now_ms() - t0 >= next_report) {
         fprintf(stderr, "[repro] t=%.0fs frames=%lu draws=%lu texsub=%lu mipmaps=%lu blits=%lu "
                         "churn=%lu\n",
                 (now_ms() - t0) / 1000.0, n_frames, n_draws, n_texsubs, n_mipmaps, n_blits,
                 n_churned);
         next_report += 10000.0;
      }
   }

   {
      double secs = (now_ms() - t0) / 1000.0;

      fprintf(stderr, "[repro] SURVIVED: %.1fs, %lu frames (%.1f fps), draws=%lu texsub=%lu "
                      "mipmaps=%lu blits=%lu churn=%lu fences=%lu waits=%lu empty_flushes=%lu\n",
              secs, n_frames, n_frames / (secs > 0 ? secs : 1), n_draws, n_texsubs, n_mipmaps,
              n_blits, n_churned, n_fences, n_fence_waits, n_empty_flushes);
   }
   return 0;
}
