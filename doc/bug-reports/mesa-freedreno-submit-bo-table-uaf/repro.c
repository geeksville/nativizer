/*
 * Stress test for the freedreno threaded-context submit/ring use-after-free.
 *
 * Companion to doc/bug-reports/mesa-freedreno-submit-bo-table-uaf.md.
 *
 * The race: one thread destroys render targets and buffers, which evicts
 * batches and reaches __fd_batch_destroy_locked() -> cleanup_submit() ->
 * fd_submit_del(); meanwhile the threaded-context worker is still executing
 * recorded driver calls that emit relocations through those rings:
 *
 *   fd_ringbuffer_sp_attach_bo_nonobj()
 *     -> check_append_bo(submit->bo_table)
 *       -> _mesa_hash_table_search_pre_hashed() -> hash_table_search()
 *
 * With the bug present this faults in hash_table_search() on the "gdrv0"
 * worker thread (typically SIGSEGV, exit 139).  With the fix it runs to
 * completion.
 *
 * Run it with the threaded context enabled:
 *   MESA_GLTHREAD=true GALLIUM_THREAD=1 ./repro --seconds 120
 *
 * SPDX-License-Identifier: MIT
 */

#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_FBOS 64
#define TEARDOWN_EVERY 8

struct thread_arg {
   unsigned idx;
};

static int g_iters = 1000000;
static int g_fbos = 24;
static int g_threads = 1;
static int g_seconds = 0;
static volatile unsigned g_progress;

static const char *VS =
   "attribute vec2 pos;\n"
   "void main() { gl_Position = vec4(pos, 0.0, 1.0); }\n";
static const char *FS =
   "precision mediump float;\n"
   "void main() { gl_FragColor = vec4(0.2, 0.4, 0.6, 1.0); }\n";

static GLuint make_program(void)
{
   GLuint vs = glCreateShader(GL_VERTEX_SHADER);
   GLuint fs = glCreateShader(GL_FRAGMENT_SHADER);
   GLuint p = glCreateProgram();

   glShaderSource(vs, 1, &VS, NULL);
   glCompileShader(vs);
   glShaderSource(fs, 1, &FS, NULL);
   glCompileShader(fs);
   glAttachShader(p, vs);
   glAttachShader(p, fs);
   glBindAttribLocation(p, 0, "pos");
   glLinkProgram(p);
   glDeleteShader(vs);
   glDeleteShader(fs);
   return p;
}

static int egl_setup(EGLDisplay *dpy, EGLSurface *surf, EGLContext *ctx)
{
   const EGLint cfg_attr[] = {
      EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
      EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
      EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
      EGL_DEPTH_SIZE, 24, EGL_NONE,
   };
   const EGLint ctx_attr[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
   const EGLint pb_attr[] = { EGL_WIDTH, 256, EGL_HEIGHT, 256, EGL_NONE };
   EGLint major = 0, minor = 0, n = 0;
   EGLConfig cfg;

   *dpy = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   if (*dpy == EGL_NO_DISPLAY || !eglInitialize(*dpy, &major, &minor))
      return -1;
   if (!eglChooseConfig(*dpy, cfg_attr, &cfg, 1, &n) || n < 1)
      return -1;
   *ctx = eglCreateContext(*dpy, cfg, EGL_NO_CONTEXT, ctx_attr);
   if (*ctx == EGL_NO_CONTEXT)
      return -1;
   *surf = eglCreatePbufferSurface(*dpy, cfg, pb_attr);
   if (*surf == EGL_NO_SURFACE)
      return -1;
   return eglMakeCurrent(*dpy, *surf, *surf, *ctx) ? 0 : -1;
}

static void *worker(void *p)
{
   struct thread_arg *a = p;
   EGLDisplay dpy;
   EGLSurface surf;
   EGLContext ctx;
   GLuint fbo[MAX_FBOS], tex[MAX_FBOS];
   GLuint prog, vbo;
   static const float verts[6] = { -1.0f, -1.0f, 3.0f, -1.0f, -1.0f, 3.0f };
   static unsigned char pix[256 * 256 * 4];
   time_t start = time(NULL);
   int it;
   unsigned i;

   if (egl_setup(&dpy, &surf, &ctx)) {
      fprintf(stderr, "[repro %u] EGL setup failed\n", a->idx);
      return NULL;
   }

   for (i = 0; i < sizeof(pix); i++)
      pix[i] = (unsigned char)(i * 7u + a->idx);

   /* Say which driver we actually got - a software fallback (llvmpipe/softpipe)
    * would make a "survived" result meaningless. */
   fprintf(stderr, "[repro %u] EGL_VERSION=%s EGL_VENDOR=%s\n"
                   "           GL_VENDOR=%s\n           GL_RENDERER=%s\n"
                   "           GL_VERSION=%s\n",
           a->idx, eglQueryString(dpy, EGL_VERSION),
           eglQueryString(dpy, EGL_VENDOR),
           (const char *)glGetString(GL_VENDOR),
           (const char *)glGetString(GL_RENDERER),
           (const char *)glGetString(GL_VERSION));

   prog = make_program();
   glGenBuffers(1, &vbo);
   glBindBuffer(GL_ARRAY_BUFFER, vbo);
   glBufferData(GL_ARRAY_BUFFER, sizeof(verts), verts, GL_STATIC_DRAW);
   glEnableVertexAttribArray(0);
   glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, 0);
   glUseProgram(prog);
   glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
   memset(fbo, 0, sizeof(fbo));
   memset(tex, 0, sizeof(tex));

   for (it = 0; it < g_iters; it++) {
      unsigned s = (unsigned)(it % g_fbos);

      if (!fbo[s]) {
         glGenTextures(1, &tex[s]);
         glBindTexture(GL_TEXTURE_2D, tex[s]);
         /* upload real pixels: this is what a game does while loading */
         glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 256, 256, 0, GL_RGBA,
                      GL_UNSIGNED_BYTE, pix);
         glGenFramebuffers(1, &fbo[s]);
         glBindFramebuffer(GL_FRAMEBUFFER, fbo[s]);
         glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
                                GL_TEXTURE_2D, tex[s], 0);
      } else {
         glBindFramebuffer(GL_FRAMEBUFFER, fbo[s]);
      }

      glViewport(0, 0, 256, 256);
      glClear(GL_COLOR_BUFFER_BIT);
      glDrawArrays(GL_TRIANGLES, 0, 3);

      /* Re-stream the vertex buffer every iteration: keeps BO churn (and the
       * relocations that walk the submit's BO hash table) high. */
      glBufferData(GL_ARRAY_BUFFER, sizeof(verts), verts, GL_STREAM_DRAW);

      /* Evict another slot: this is what ends a batch and frees its submit
       * (and both of its BO hash tables) while the tc worker may still be
       * emitting relocations into it.  No glFinish()/glReadPixels() so that
       * the queue stays busy. */
      if ((it % TEARDOWN_EVERY) == 0) {
         unsigned t = (s + 3u) % g_fbos;
         if (fbo[t]) {
            glDeleteFramebuffers(1, &fbo[t]);
            fbo[t] = 0;
         }
         if (tex[t]) {
            glDeleteTextures(1, &tex[t]);
            tex[t] = 0;
         }
      }

      if ((it % 500) == 0) {
         __sync_fetch_and_add(&g_progress, 500);
         if (g_seconds && (time(NULL) - start) >= g_seconds)
            break;
      }
   }

   fprintf(stderr, "[repro %u] done: %d iterations\n", a->idx, it);
   return NULL;
}

int main(int argc, char **argv)
{
   pthread_t th[64];
   struct thread_arg args[64];
   time_t start;
   int i;

   for (i = 1; i < argc; i++) {
      if (!strcmp(argv[i], "--iters") && i + 1 < argc)
         g_iters = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--fbos") && i + 1 < argc)
         g_fbos = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--threads") && i + 1 < argc)
         g_threads = atoi(argv[++i]);
      else if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
         g_seconds = atoi(argv[++i]);
      else {
         fprintf(stderr, "usage: %s [--iters N] [--fbos N] [--threads N] [--seconds N]\n", argv[0]);
         return 2;
      }
   }
   if (g_fbos < 4)
      g_fbos = 4;
   if (g_fbos > MAX_FBOS)
      g_fbos = MAX_FBOS;
   if (g_threads < 1)
      g_threads = 1;
   if (g_threads > 64)
      g_threads = 64;

   fprintf(stderr, "[repro] threads=%d fbos=%d iters=%d seconds=%d\n",
           g_threads, g_fbos, g_iters, g_seconds);
   if (!getenv("MESA_GLTHREAD"))
      fprintf(stderr, "[repro] note: run with MESA_GLTHREAD=true GALLIUM_THREAD=1 "
                      "(the threaded context is what the bug needs)\n");

   start = time(NULL);
   for (i = 0; i < g_threads; i++) {
      args[i].idx = (unsigned)i;
      if (pthread_create(&th[i], NULL, worker, &args[i])) {
         fprintf(stderr, "[repro] pthread_create failed\n");
         return 1;
      }
   }
   for (i = 0; i < g_threads; i++)
      pthread_join(th[i], NULL);

   fprintf(stderr, "[repro] survived: ~%u iterations in %lds (no crash)\n",
           g_progress, (long)(time(NULL) - start));
   return 0;
}
