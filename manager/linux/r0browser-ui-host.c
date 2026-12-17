/*
 * R0Browser manager window host for Linux.
 *
 * The Windows build opens its management interface in a standalone window of
 * the system browser (Chromium in application mode). Linux has no such mode
 * for the browsers it ships, so this small host renders the same page in a
 * WebKit2GTK view - the engine behind every modern Linux browser - inside its
 * own window.
 *
 * Usage:
 *   r0browser-ui-host [--server-root <dir>] [--server-port <port>]
 *                      [--server-python <path>] [--snapshot <png>] [url]
 *
 * With --server-root the host also owns the local service: it starts the
 * bundled backend when nothing answers on the port, shows a short loading page
 * until the service is ready and closes again when the service goes away.
 */

#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <gtk/gtk.h>
#include <webkit2/webkit2.h>
#include <cairo.h>

#define DEFAULT_PORT 19740
#define WINDOW_WIDTH 1564
#define WINDOW_HEIGHT 945

typedef struct {
    GtkWidget *window;
    WebKitWebView *web_view;
    char *server_root;
    char *server_python;
    char *snapshot_path;
    char *target_url;
    int server_port;
    gint64 service_deadline;
    GPid service_pid;
    int unreachable_checks;
    gboolean service_started;
    gboolean snapshot_pending;
} Host;

static Host host = {0};

/* ------------------------------------------------------------------------- */
/* small helpers                                                             */
/* ------------------------------------------------------------------------- */

static char *data_directory(void)
{
    const char *override = g_getenv("CLEARCOTE_MANAGER_DATA");
    if (override && *override) {
        return g_strdup(override);
    }
    const char *xdg = g_getenv("XDG_DATA_HOME");
    if (xdg && *xdg) {
        return g_build_filename(xdg, "r0browser", NULL);
    }
    return g_build_filename(g_get_home_dir(), ".local", "share", "r0browser", NULL);
}

static char *cache_directory(void)
{
    const char *xdg = g_getenv("XDG_CACHE_HOME");
    if (xdg && *xdg) {
        return g_build_filename(xdg, "r0browser", NULL);
    }
    return g_build_filename(g_get_home_dir(), ".cache", "r0browser", NULL);
}

static char *bundled_runtime_directory(const char *root);

/* Return the architecture the bundled runtime was built for. */
static char *bundled_runtime_architecture(const char *root)
{
    char *directory = bundled_runtime_directory(root);
    if (!directory) {
        return NULL;
    }
    char *path = g_build_filename(directory, "runtime.json", NULL);
    g_free(directory);
    char *architecture = NULL;
    gchar *contents = NULL;
    gsize length = 0;
    if (g_file_get_contents(path, &contents, &length, NULL)) {
        /* The manifest is a flat object with a string field, so the value is
         * read without pulling in a JSON parser. */
        const char *marker = "\"arch\"";
        char *found = strstr(contents, marker);
        if (found) {
            char *colon = strchr(found, ':');
            if (colon) {
                char *open = strchr(colon, '"');
                if (open) {
                    char *close = strchr(open + 1, '"');
                    if (close) {
                        architecture = g_strndup(open + 1, close - open - 1);
                    }
                }
            }
        }
    }
    g_free(contents);
    g_free(path);
    return architecture;
}

static char *host_architecture(void)
{
#if defined(__aarch64__)
    return g_strdup("aarch64");
#elif defined(__x86_64__)
    return g_strdup("x86_64");
#else
    return g_strdup("unknown");
#endif
}

/* Compare two architecture names.
 *
 * The same board is called aarch64 by the compiler, by the runtime manifest
 * and by the machine, but arm64 by other tools. Both names therefore mean
 * the same machine here. */
static gboolean same_architecture(const char *left, const char *right)
{
    if (!left || !*left || !right || !*right) {
        return TRUE;
    }
    if (g_strcmp0(left, right) == 0) {
        return TRUE;
    }
    return (g_strcmp0(left, "aarch64") == 0 && g_strcmp0(right, "arm64") == 0) ||
           (g_strcmp0(left, "arm64") == 0 && g_strcmp0(right, "aarch64") == 0);
}

static gboolean is_executable(const char *path)
{
    return path && *path && access(path, X_OK) == 0;
}

/* Return the directory that holds the bundled runtime.
 *
 * The runtime sits next to the management service in the application image and
 * inside the resources of the application bundle on macOS, so both places are
 * accepted. */
static char *bundled_runtime_directory(const char *root)
{
    const char *relative[] = {"runtime", "../runtime"};
    for (size_t index = 0; index < sizeof(relative) / sizeof(relative[0]); index++) {
        char *candidate = g_build_filename(root, relative[index], "runtime.json", NULL);
        if (g_file_test(candidate, G_FILE_TEST_EXISTS)) {
            char *directory = g_build_filename(root, relative[index], NULL);
            g_free(candidate);
            return directory;
        }
        g_free(candidate);
    }
    return NULL;
}

/* Pick the interpreter that runs the bundled backend. */
static char *resolve_python(const char *root)
{
    if (is_executable(host.server_python)) {
        return g_strdup(host.server_python);
    }
    char *runtime = bundled_runtime_directory(root);
    if (runtime) {
        char *bundled = g_build_filename(runtime, "python", "bin", "python3", NULL);
        g_free(runtime);
        if (is_executable(bundled)) {
            char *architecture = bundled_runtime_architecture(root);
            char *current = host_architecture();
            gboolean matches = same_architecture(architecture, current);
            g_free(architecture);
            g_free(current);
            if (matches) {
                return bundled;
            }
            g_free(bundled);
        } else {
            g_free(bundled);
        }
    }
    const char *candidates[] = {
        "/usr/local/bin/python3",
        "/usr/bin/python3",
        "/bin/python3",
    };
    for (size_t index = 0; index < sizeof(candidates) / sizeof(candidates[0]); index++) {
        if (is_executable(candidates[index])) {
            return g_strdup(candidates[index]);
        }
    }
    return g_strdup("/usr/bin/python3");
}

/* Look for the management service beside the program. */
static char *discover_server_root(void)
{
    const char *explicit_root = g_getenv("R0BROWSER_SERVER_ROOT");
    if (explicit_root && *explicit_root) {
        return g_strdup(explicit_root);
    }
    char *program = g_file_read_link("/proc/self/exe", NULL);
    if (program) {
        char *directory = g_path_get_dirname(program);
        /* usr/bin/r0browser-ui-host -> usr/lib/r0browser/agent */
        const char *relative[] = {
            "../lib/r0browser/agent",
            "../../lib/r0browser/agent",
            "../share/r0browser/agent",
            "..",
            "../lib/r0browser",
        };
        for (size_t index = 0; index < sizeof(relative) / sizeof(relative[0]); index++) {
            char *candidate = g_build_filename(directory, relative[index], "manager", "server.py", NULL);
            if (g_file_test(candidate, G_FILE_TEST_EXISTS)) {
                char *root = g_build_filename(directory, relative[index], NULL);
                g_free(candidate);
                g_free(directory);
                g_free(program);
                return root;
            }
            g_free(candidate);
        }
        g_free(directory);
        g_free(program);
    }
    return NULL;
}

/* ------------------------------------------------------------------------- */
/* the local service                                                         */
/* ------------------------------------------------------------------------- */

static gboolean service_reachable(int port)
{
    int socket_fd = socket(AF_INET, SOCK_STREAM, 0);
    if (socket_fd < 0) {
        return FALSE;
    }
    struct sockaddr_in address;
    memset(&address, 0, sizeof(address));
    address.sin_family = AF_INET;
    address.sin_port = htons((unsigned short)port);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    struct timeval timeout;
    timeout.tv_sec = 3;
    timeout.tv_usec = 0;
    setsockopt(socket_fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    if (connect(socket_fd, (struct sockaddr *)&address, sizeof(address)) != 0) {
        close(socket_fd);
        return FALSE;
    }
    /* The service only answers requests that carry the exact authority it was
     * started with, so the port has to be part of the Host header. */
    char *request = g_strdup_printf(
        "GET /api/state HTTP/1.0\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n",
        host.server_port);
    ssize_t written = write(socket_fd, request, strlen(request));
    (void)written;
    g_free(request);
    char buffer[512];
    ssize_t read_bytes = read(socket_fd, buffer, sizeof(buffer) - 1);
    close(socket_fd);
    if (read_bytes <= 0) {
        return FALSE;
    }
    buffer[read_bytes] = '\0';
    return strstr(buffer, " 200 ") != NULL;
}

static void on_service_exit(GPid pid, gint status, gpointer data)
{
    (void)status;
    (void)data;
    g_spawn_close_pid(pid);
    host.service_pid = 0;
}

static void start_service(const char *root)
{
    char *script = g_build_filename(root, "manager", "server.py", NULL);
    if (!g_file_test(script, G_FILE_TEST_EXISTS)) {
        g_printerr("r0browser: missing server.py in %s\n", root);
        g_free(script);
        return;
    }
    char *python = resolve_python(root);
    char *port_text = g_strdup_printf("%d", host.server_port);

    char *data = data_directory();
    char *log_directory = g_build_filename(data, "logs", NULL);
    g_mkdir_with_parents(data, 0700);
    g_mkdir_with_parents(log_directory, 0700);
    char *log_path = g_build_filename(log_directory, "service.log", NULL);
    char *cache = cache_directory();
    char *bytecode = g_build_filename(cache, "pycache", NULL);

    g_printerr("r0browser: service interpreter %s\n", python);

    pid_t pid = fork();
    if (pid == 0) {
        setsid();
        int log = open(log_path, O_WRONLY | O_CREAT | O_APPEND, 0600);
        if (log >= 0) {
            dup2(log, STDOUT_FILENO);
            dup2(log, STDERR_FILENO);
            close(log);
        }
        int null = open("/dev/null", O_RDONLY);
        if (null >= 0) {
            dup2(null, STDIN_FILENO);
            close(null);
        }
        setenv("PYTHONPYCACHEPREFIX", bytecode, 1);
        char *arguments[] = {python, script, "--port", port_text, NULL};
        execv(python, arguments);
        _exit(127);
    }
    if (pid > 0) {
        host.service_started = TRUE;
        host.service_pid = pid;
        g_child_watch_add((GPid)pid, on_service_exit, NULL);
    } else {
        g_printerr("r0browser: cannot start service: %s\n", strerror(errno));
    }

    g_free(bytecode);
    g_free(cache);
    g_free(log_path);
    g_free(log_directory);
    g_free(data);
    g_free(port_text);
    g_free(python);
    g_free(script);
}

/* ------------------------------------------------------------------------- */
/* pages                                                                     */
/* ------------------------------------------------------------------------- */

static const char *LOADING_PAGE =
    "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><style>"
    "html,body{height:100%;margin:0}"
    "body{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:18px;"
    "background:#fff6fa;color:#462c3b;"
    "font-family:-apple-system,'PingFang SC','Noto Sans SC','Helvetica Neue',sans-serif}"
    ".mark{width:64px;height:64px;border-radius:20px;background:#fbd9e8;border:1px solid rgba(174,93,129,.22);"
    "display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700;letter-spacing:.5px}"
    ".title{font-size:17px;font-weight:600}"
    ".hint{font-size:13px;color:#8a6f7c}"
    ".bar{width:180px;height:4px;border-radius:2px;background:#f3dce7;overflow:hidden}"
    ".bar span{display:block;width:40%;height:100%;background:#e08bb0;border-radius:2px;"
    "animation:slide 1.1s ease-in-out infinite}"
    "@keyframes slide{from{transform:translateX(-100%)}to{transform:translateX(250%)}}"
    "</style></head><body>"
    "<div class=\"mark\">R0</div>"
    "<div class=\"title\">正在启动 R0Browser 本地服务</div>"
    "<div class=\"bar\"><span></span></div>"
    "<div class=\"hint\">启动完成后会自动打开管理器界面</div>"
    "</body></html>";

static const char *ERROR_PAGE =
    "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><style>"
    "html,body{height:100%;margin:0}"
    "body{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:16px;"
    "background:#fff6fa;color:#462c3b;"
    "font-family:-apple-system,'PingFang SC','Noto Sans SC','Helvetica Neue',sans-serif}"
    ".mark{width:64px;height:64px;border-radius:20px;background:#fbd9e8;border:1px solid rgba(174,93,129,.22);"
    "display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:700}"
    ".title{font-size:17px;font-weight:600}"
    ".hint{font-size:13px;color:#8a6f7c}"
    "</style></head><body>"
    "<div class=\"mark\">R0</div>"
    "<div class=\"title\">本地服务启动失败</div>"
    "<div class=\"hint\">请在终端运行 start-manager.sh 查看详细日志</div>"
    "</body></html>";

static void show_page(const char *html)
{
    webkit_web_view_load_html(host.web_view, html, NULL);
}

/* ------------------------------------------------------------------------- */
/* snapshot                                                                  */
/* ------------------------------------------------------------------------- */

static void write_snapshot(cairo_surface_t *surface)
{
    int width = cairo_image_surface_get_width(surface);
    int height = cairo_image_surface_get_height(surface);
    if (width <= 0 || height <= 0) {
        width = gtk_widget_get_allocated_width(GTK_WIDGET(host.web_view));
        height = gtk_widget_get_allocated_height(GTK_WIDGET(host.web_view));
    }
    cairo_surface_t *image = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, width, height);
    cairo_t *context = cairo_create(image);
    cairo_set_source_surface(context, surface, 0, 0);
    cairo_paint(context);
    cairo_destroy(context);
    cairo_surface_flush(image);
    GdkPixbuf *pixbuf = gdk_pixbuf_get_from_surface(image, 0, 0, width, height);
    if (!pixbuf) {
        g_printerr("r0browser: cannot convert the snapshot\n");
    } else {
        GError *error = NULL;
        if (!gdk_pixbuf_save(pixbuf, host.snapshot_path, "png", &error, NULL)) {
            g_printerr("r0browser: cannot write snapshot: %s\n",
                       error ? error->message : "unknown");
            g_clear_error(&error);
        } else {
            g_printerr("r0browser: snapshot written to %s\n", host.snapshot_path);
        }
        g_object_unref(pixbuf);
    }
    cairo_surface_destroy(image);
}

static void on_snapshot_ready(GObject *source, GAsyncResult *result, gpointer data)
{
    (void)data;
    GError *error = NULL;
    cairo_surface_t *surface =
        webkit_web_view_get_snapshot_finish(WEBKIT_WEB_VIEW(source), result, &error);
    if (!surface) {
        g_printerr("r0browser: snapshot failed: %s\n", error ? error->message : "unknown");
        g_clear_error(&error);
        gtk_main_quit();
        return;
    }
    write_snapshot(surface);
    cairo_surface_destroy(surface);
    gtk_main_quit();
}

static void take_snapshot(void)
{
    webkit_web_view_get_snapshot(host.web_view, WEBKIT_SNAPSHOT_REGION_VISIBLE,
                                  WEBKIT_SNAPSHOT_OPTIONS_NONE, NULL, on_snapshot_ready, NULL);
}

static gboolean snapshot_after_fonts(gpointer data)
{
    (void)data;
    take_snapshot();
    return G_SOURCE_REMOVE;
}

/* Wait for the interface to be filled with data.
 *
 * The picture is only comparable with the other platforms when the page has
 * finished its first round of requests, so the fonts are awaited and the
 * marker of the connection state is watched. The marker carries a class, not
 * a text, and therefore works in every interface language. */
static const char *READY_SCRIPT =
    "Promise.all(["
    "  document.fonts.ready,"
    "  new Promise((resolve) => {"
    "    const started = Date.now();"
    "    const tick = () => {"
    "      const marker = document.querySelector('span.connection');"
    "      if (marker && !marker.classList.contains('offline')) { resolve(true); return; }"
    "      if (Date.now() - started > 30000) { resolve(true); return; }"
    "      setTimeout(tick, 150);"
    "    };"
    "    tick();"
    "  })"
    "]).then(() => true)";

static void on_javascript_ready(GObject *source, GAsyncResult *result, gpointer data)
{
    (void)source;
    (void)result;
    (void)data;
    /* The data is there; give the layout a moment to settle and then take the
     * picture. */
    g_timeout_add(6000, snapshot_after_fonts, NULL);
}

/* ------------------------------------------------------------------------- */
/* service life cycle                                                        */
/* ------------------------------------------------------------------------- */

static void load_interface(const char *url)
{
    webkit_web_view_load_uri(host.web_view, url);
}

static gboolean monitor_service(gpointer data);

/* Wait for the service without blocking the main loop.
 *
 * A blocking wait would freeze the interface, and with it the loading page,
 * for as long as the backend needs to start. Polling from the main loop keeps
 * the animation running and lets the window appear right away. */
static gboolean wait_for_service(gpointer data)
{
    (void)data;
    if (service_reachable(host.server_port)) {
        load_interface(host.target_url);
        g_timeout_add(3000, monitor_service, NULL);
        return G_SOURCE_REMOVE;
    }
    if (g_get_monotonic_time() >= host.service_deadline) {
        show_page(ERROR_PAGE);
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

static gboolean monitor_service(gpointer data)
{
    (void)data;
    if (service_reachable(host.server_port)) {
        host.unreachable_checks = 0;
        return G_SOURCE_CONTINUE;
    }
    host.unreachable_checks++;
    if (host.unreachable_checks >= 2) {
        gtk_main_quit();
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

static void on_load_changed(WebKitWebView *view, WebKitLoadEvent event, gpointer data)
{
    (void)view;
    (void)data;
    if (event != WEBKIT_LOAD_FINISHED) {
        return;
    }
    if (!host.snapshot_path || host.snapshot_pending) {
        return;
    }
    /* The loading page is replaced by the interface, and both finish loading.
     * Only the interface itself is worth capturing, so the address of the
     * finished page decides whether a picture is taken. */
    const char *uri = webkit_web_view_get_uri(host.web_view);
    if (!uri || !host.target_url || !g_str_has_prefix(uri, host.target_url)) {
        return;
    }
    host.snapshot_pending = TRUE;
    webkit_web_view_evaluate_javascript(
        host.web_view, READY_SCRIPT, -1, NULL, NULL, NULL,
        on_javascript_ready, NULL);
}

static void on_destroy(GtkWidget *widget, gpointer data)
{
    (void)widget;
    (void)data;
    if (host.service_started && host.service_pid > 0) {
        kill((pid_t)host.service_pid, SIGTERM);
    }
}

/* ------------------------------------------------------------------------- */
/* entry point                                                               */
/* ------------------------------------------------------------------------- */

int main(int argc, char **argv)
{
    char *target = NULL;
    for (int index = 1; index < argc; index++) {
        const char *argument = argv[index];
        if (g_strcmp0(argument, "--snapshot") == 0 && index + 1 < argc) {
            host.snapshot_path = g_strdup(argv[++index]);
        } else if (g_strcmp0(argument, "--server-root") == 0 && index + 1 < argc) {
            host.server_root = g_strdup(argv[++index]);
        } else if (g_strcmp0(argument, "--server-python") == 0 && index + 1 < argc) {
            host.server_python = g_strdup(argv[++index]);
        } else if (g_strcmp0(argument, "--server-port") == 0 && index + 1 < argc) {
            host.server_port = atoi(argv[++index]);
        } else if (!target) {
            target = g_strdup(argument);
        }
    }
    if (host.server_port <= 0) {
        host.server_port = DEFAULT_PORT;
    }

    gtk_init(&argc, &argv);

    if (!host.server_root) {
        host.server_root = discover_server_root();
    }

    char *url = NULL;
    if (target && *target) {
        url = g_strdup(target);
    } else {
        url = g_strdup_printf("http://127.0.0.1:%d/", host.server_port);
    }
    host.target_url = g_strdup(url);

    host.window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(host.window), "R0Browser");
    gtk_window_set_default_size(GTK_WINDOW(host.window), WINDOW_WIDTH, WINDOW_HEIGHT);
    if (host.snapshot_path) {
        /* Without decorations the content area is exactly the size that was
         * asked for, which keeps the picture comparable with the other
         * platforms. */
        gtk_window_set_decorated(GTK_WINDOW(host.window), FALSE);
    }

    host.web_view = WEBKIT_WEB_VIEW(webkit_web_view_new());
    gtk_container_add(GTK_CONTAINER(host.window), GTK_WIDGET(host.web_view));

    g_signal_connect(host.web_view, "load-changed", G_CALLBACK(on_load_changed), NULL);
    g_signal_connect(host.window, "destroy", G_CALLBACK(on_destroy), NULL);

    gtk_widget_show_all(host.window);

    if (host.server_root) {
        show_page(LOADING_PAGE);
        if (service_reachable(host.server_port)) {
            load_interface(url);
            g_timeout_add(3000, monitor_service, NULL);
        } else {
            start_service(host.server_root);
            host.service_deadline = g_get_monotonic_time() + 60 * G_USEC_PER_SEC;
            g_timeout_add(300, wait_for_service, NULL);
        }
    } else {
        load_interface(url);
    }

    gtk_main();

    g_free(url);
    g_free(host.target_url);
    g_free(host.server_root);
    g_free(host.server_python);
    g_free(host.snapshot_path);
    return 0;
}
