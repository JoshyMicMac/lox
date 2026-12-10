/* lox-mouse: Windows "Enhance pointer precision" for Linux.
 *
 *   lox-mouse                 run the service (root): grab mice, emit accelerated motion
 *   lox-mouse ctl windows     switch to Windows acceleration (default)
 *   lox-mouse ctl raw         switch to raw 1:1 motion (fullscreen games, like Windows raw input)
 *   lox-mouse ctl status      print the current mode
 *
 * Each physical mouse is grabbed (EVIOCGRAB) so only this service reads it. Its
 * motion goes through the measured Windows model (ballistics.h) and comes out of
 * one virtual device, "Lox Windows Pointer", which KWin is told to leave flat
 * (no extra acceleration; see /etc/xdg/kcminputrc). Buttons and wheels pass
 * through unchanged. If the service stops, the grabs are released and the
 * desktop gets the physical mice back with its normal acceleration.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include "ballistics.h"

#define VIRTUAL_NAME "Lox Windows Pointer"
#define VIRTUAL_VENDOR 0x1209 /* pid.codes */
#define VIRTUAL_PRODUCT 0x0001
#define CONTROL_PATH "/run/lox-mouse/control"
#define MAX_SOURCES 32

#define NBITS(x) ((((x) - 1) / (sizeof(long) * 8)) + 1)
static bool has_bit(const unsigned long *bits, int bit)
{
    return (bits[bit / (sizeof(long) * 8)] >> (bit % (sizeof(long) * 8))) & 1;
}

struct source {
    int fd;
    char path[300];
    int dx, dy;     /* motion collected in the current frame */
    bool pending;   /* other events written to the virtual device this frame */
};

static struct source sources[MAX_SOURCES];
static int uinput_fd = -1;
static int epoll_fd = -1;
static bool raw_mode = false;
static struct lox_ballistics ballistics;
static volatile sig_atomic_t stop;

static void on_signal(int sig) { (void)sig; stop = 1; }

/* ------------------------------------------------------------ virtual device */

static int emit(int type, int code, int value)
{
    struct input_event ev = {.type = type, .code = code, .value = value};
    return write(uinput_fd, &ev, sizeof ev) == sizeof ev ? 0 : -1;
}

static int create_virtual(void)
{
    int fd = open("/dev/uinput", O_WRONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        perror("lox-mouse: /dev/uinput");
        return -1;
    }
    ioctl(fd, UI_SET_EVBIT, EV_SYN);
    ioctl(fd, UI_SET_EVBIT, EV_KEY);
    ioctl(fd, UI_SET_EVBIT, EV_REL);
    for (int b = BTN_LEFT; b <= BTN_TASK; b++)
        ioctl(fd, UI_SET_KEYBIT, b);
    int rels[] = {REL_X, REL_Y, REL_WHEEL, REL_HWHEEL, REL_WHEEL_HI_RES, REL_HWHEEL_HI_RES};
    for (size_t i = 0; i < sizeof rels / sizeof rels[0]; i++)
        ioctl(fd, UI_SET_RELBIT, rels[i]);

    struct uinput_setup setup = {0};
    setup.id.bustype = BUS_VIRTUAL;
    setup.id.vendor = VIRTUAL_VENDOR;
    setup.id.product = VIRTUAL_PRODUCT;
    snprintf(setup.name, sizeof setup.name, "%s", VIRTUAL_NAME);
    if (ioctl(fd, UI_DEV_SETUP, &setup) < 0 || ioctl(fd, UI_DEV_CREATE) < 0) {
        perror("lox-mouse: creating virtual device");
        close(fd);
        return -1;
    }
    return fd;
}

/* ------------------------------------------------------------- source mice */

/* A mouse: relative X/Y + left button, and no keyboard keys (combo devices are left alone). */
static bool is_plain_mouse(int fd)
{
    unsigned long ev[NBITS(EV_MAX + 1)] = {0}, rel[NBITS(REL_MAX + 1)] = {0}, key[NBITS(KEY_MAX + 1)] = {0};
    char name[256] = "";
    ioctl(fd, EVIOCGNAME(sizeof name), name);
    if (strcmp(name, VIRTUAL_NAME) == 0)
        return false;
    if (ioctl(fd, EVIOCGBIT(0, sizeof ev), ev) < 0 || !has_bit(ev, EV_REL) || !has_bit(ev, EV_KEY))
        return false;
    ioctl(fd, EVIOCGBIT(EV_REL, sizeof rel), rel);
    ioctl(fd, EVIOCGBIT(EV_KEY, sizeof key), key);
    if (!has_bit(rel, REL_X) || !has_bit(rel, REL_Y) || !has_bit(key, BTN_LEFT))
        return false;
    if (has_bit(key, KEY_A) || has_bit(key, KEY_SPACE))
        return false;
    return true;
}

static void add_source(const char *path)
{
    for (int i = 0; i < MAX_SOURCES; i++)
        if (sources[i].fd >= 0 && strcmp(sources[i].path, path) == 0)
            return;
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return;
    if (!is_plain_mouse(fd) || ioctl(fd, EVIOCGRAB, 1) < 0) {
        close(fd);
        return;
    }
    for (int i = 0; i < MAX_SOURCES; i++) {
        if (sources[i].fd >= 0)
            continue;
        sources[i] = (struct source){.fd = fd};
        snprintf(sources[i].path, sizeof sources[i].path, "%s", path);
        struct epoll_event e = {.events = EPOLLIN, .data.u32 = (uint32_t)i};
        epoll_ctl(epoll_fd, EPOLL_CTL_ADD, fd, &e);
        char name[256] = "";
        ioctl(fd, EVIOCGNAME(sizeof name), name);
        fprintf(stderr, "lox-mouse: using %s (%s)\n", path, name);
        return;
    }
    close(fd); /* table full */
}

static void remove_source(int i)
{
    fprintf(stderr, "lox-mouse: released %s\n", sources[i].path);
    epoll_ctl(epoll_fd, EPOLL_CTL_DEL, sources[i].fd, NULL);
    close(sources[i].fd);
    sources[i].fd = -1;
}

static void scan_inputs(void)
{
    DIR *d = opendir("/dev/input");
    if (!d)
        return;
    struct dirent *de;
    while ((de = readdir(d))) {
        if (strncmp(de->d_name, "event", 5) != 0)
            continue;
        char path[300];
        snprintf(path, sizeof path, "/dev/input/%s", de->d_name);
        add_source(path);
    }
    closedir(d);
}

static void handle_source(int i)
{
    struct source *s = &sources[i];
    struct input_event evs[64];
    for (;;) {
        ssize_t n = read(s->fd, evs, sizeof evs);
        if (n < 0) {
            if (errno == EAGAIN || errno == EINTR)
                return;
            remove_source(i); /* unplugged */
            return;
        }
        for (size_t j = 0; j < (size_t)n / sizeof evs[0]; j++) {
            struct input_event *ev = &evs[j];
            if (ev->type == EV_REL && ev->code == REL_X) {
                s->dx += ev->value;
            } else if (ev->type == EV_REL && ev->code == REL_Y) {
                s->dy += ev->value;
            } else if (ev->type == EV_SYN && ev->code == SYN_DROPPED) {
                s->dx = s->dy = 0;
            } else if (ev->type == EV_SYN && ev->code == SYN_REPORT) {
                if (s->dx || s->dy) {
                    int ox = s->dx, oy = s->dy;
                    if (!raw_mode)
                        lox_ballistics_apply(&ballistics, s->dx, s->dy, &ox, &oy);
                    if (ox)
                        emit(EV_REL, REL_X, ox);
                    if (oy)
                        emit(EV_REL, REL_Y, oy);
                    s->pending = s->pending || ox || oy;
                    s->dx = s->dy = 0;
                }
                if (s->pending)
                    emit(EV_SYN, SYN_REPORT, 0);
                s->pending = false;
            } else if (ev->type == EV_KEY || ev->type == EV_REL) {
                emit(ev->type, ev->code, ev->value); /* buttons, wheels */
                s->pending = true;
            }
        }
    }
}

/* ----------------------------------------------------------------- control */

static int open_control(void)
{
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", CONTROL_PATH);
    unlink(CONTROL_PATH);
    if (fd < 0 || bind(fd, (struct sockaddr *)&a, sizeof a) < 0 || listen(fd, 4) < 0) {
        perror("lox-mouse: control socket");
        if (fd >= 0)
            close(fd);
        return -1;
    }
    chmod(CONTROL_PATH, 0666); /* any local user may switch raw/windows mode */
    return fd;
}

static void handle_control(int lfd)
{
    int c = accept4(lfd, NULL, NULL, SOCK_CLOEXEC);
    if (c < 0)
        return;
    struct timeval tv = {.tv_sec = 1};
    setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    char buf[32] = "";
    ssize_t n = read(c, buf, sizeof buf - 1);
    if (n > 0) {
        buf[strcspn(buf, "\r\n")] = 0;
        if (strcmp(buf, "raw") == 0)
            raw_mode = true;
        else if (strcmp(buf, "windows") == 0)
            raw_mode = false;
        const char *reply = raw_mode ? "raw\n" : "windows\n";
        if (write(c, reply, strlen(reply)) < 0) { /* client went away */ }
    }
    close(c);
}

static int ctl(const char *cmd)
{
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", CONTROL_PATH);
    if (fd < 0 || connect(fd, (struct sockaddr *)&a, sizeof a) < 0) {
        fprintf(stderr, "lox-mouse: service not running (%s)\n", CONTROL_PATH);
        return 1;
    }
    if (write(fd, cmd, strlen(cmd)) < 0 || write(fd, "\n", 1) < 0)
        return 1;
    char buf[32] = "";
    ssize_t n = read(fd, buf, sizeof buf - 1);
    if (n > 0)
        fputs(buf, stdout);
    close(fd);
    return 0;
}

/* -------------------------------------------------------------------- main */

int main(int argc, char **argv)
{
    if (argc == 3 && strcmp(argv[1], "ctl") == 0)
        return ctl(argv[2]);
    if (argc != 1) {
        fprintf(stderr, "usage: lox-mouse | lox-mouse ctl windows|raw|status\n");
        return 2;
    }

    for (int i = 0; i < MAX_SOURCES; i++)
        sources[i].fd = -1;
    lox_ballistics_init(&ballistics, 0.8);
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);

    uinput_fd = create_virtual();
    epoll_fd = epoll_create1(EPOLL_CLOEXEC);
    int ino = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    int ctl_fd = open_control();
    if (uinput_fd < 0 || epoll_fd < 0 || ino < 0)
        return 1;
    inotify_add_watch(ino, "/dev/input", IN_CREATE | IN_ATTRIB);
    struct epoll_event e = {.events = EPOLLIN, .data.u32 = 1000};
    epoll_ctl(epoll_fd, EPOLL_CTL_ADD, ino, &e);
    if (ctl_fd >= 0) {
        e.data.u32 = 1001;
        epoll_ctl(epoll_fd, EPOLL_CTL_ADD, ctl_fd, &e);
    }
    usleep(200000); /* let the desktop see the virtual device before grabbing */
    scan_inputs();

    while (!stop) {
        struct epoll_event evs[16];
        int n = epoll_wait(epoll_fd, evs, 16, -1);
        for (int i = 0; i < n; i++) {
            uint32_t id = evs[i].data.u32;
            if (id == 1000) {
                char buf[4096];
                while (read(ino, buf, sizeof buf) > 0) {
                }
                scan_inputs(); /* new or re-permissioned /dev/input/event* */
            } else if (id == 1001) {
                handle_control(ctl_fd);
            } else if (id < MAX_SOURCES && sources[id].fd >= 0) {
                handle_source((int)id);
            }
        }
    }

    for (int i = 0; i < MAX_SOURCES; i++)
        if (sources[i].fd >= 0)
            close(sources[i].fd); /* releases the grab */
    ioctl(uinput_fd, UI_DEV_DESTROY);
    unlink(CONTROL_PATH);
    return 0;
}
