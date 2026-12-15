#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <CoreGraphics/CoreGraphics.h>

extern char **environ;

static const char *repository = "/Users/yuki/dev/stock-pj";
static const char *exit_status_path =
    "/Users/yuki/dev/stock-pj/data/automation/marketspeed-forward.last-exit";

static int wait_for(pid_t pid) {
    int status = 0;
    while (waitpid(pid, &status, 0) == -1) {
        if (errno != EINTR) return 71;
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 71;
}

static int spawn_wait(const char *path, char *const argv[]) {
    pid_t pid = 0;
    int error = posix_spawn(&pid, path, NULL, NULL, argv, environ);
    if (error != 0) {
        fprintf(stderr, "spawn failed for %s: %s\n", path, strerror(error));
        return 71;
    }
    return wait_for(pid);
}

static void redirect_logs(void) {
    const char *stdout_path =
        "/Users/yuki/dev/stock-pj/data/automation/marketspeed-forward.stdout.log";
    const char *stderr_path =
        "/Users/yuki/dev/stock-pj/data/automation/marketspeed-forward.stderr.log";
    int out = open(stdout_path, O_WRONLY | O_CREAT | O_APPEND, 0600);
    int err = open(stderr_path, O_WRONLY | O_CREAT | O_APPEND, 0600);
    if (out >= 0) {
        dup2(out, STDOUT_FILENO);
        close(out);
    }
    if (err >= 0) {
        dup2(err, STDERR_FILENO);
        close(err);
    }
}

static bool safe_token(const char *value) {
    size_t length = strlen(value);
    if (length == 0 || length > 96) return false;
    for (size_t index = 0; index < length; index++) {
        char current = value[index];
        if (!((current >= 'a' && current <= 'z')
                || (current >= 'A' && current <= 'Z')
                || (current >= '0' && current <= '9')
                || current == '-' || current == '_')) return false;
    }
    return true;
}

static const char *parse_mode(int argc, char **argv, const char **run_token) {
    const char *mode = "scheduled";
    *run_token = NULL;
    for (int index = 1; index < argc; index++) {
        if (strncmp(argv[index], "-psn_", 5) == 0) continue;
        if (strncmp(argv[index], "--run-token=", 12) == 0) {
            const char *candidate = argv[index] + 12;
            if (*run_token != NULL || !safe_token(candidate)) return NULL;
            *run_token = candidate;
            continue;
        }
        if (strcmp(argv[index], "probe") == 0
                || strcmp(argv[index], "scheduled") == 0
                || strcmp(argv[index], "request-screen-permission") == 0) {
            mode = argv[index];
            continue;
        }
        return NULL;
    }
    return mode;
}

static int write_exit_status(const char *run_token, int result) {
    if (run_token == NULL) return 0;
    char temporary[512];
    snprintf(temporary, sizeof(temporary), "%s.%d", exit_status_path, getpid());
    int descriptor = open(temporary, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (descriptor < 0) return 74;
    if (dprintf(descriptor, "%s %d\n", run_token, result) < 0
            || fsync(descriptor) != 0 || close(descriptor) != 0) {
        unlink(temporary);
        return 74;
    }
    if (rename(temporary, exit_status_path) != 0) {
        unlink(temporary);
        return 74;
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *run_token = NULL;
    const char *mode = parse_mode(argc, argv, &run_token);
    if (mode == NULL) return 64;
    redirect_logs();
    if (chdir(repository) != 0) {
        fprintf(stderr, "cannot chdir to repository: %s\n", strerror(errno));
        return 72;
    }
    bool screen_capture_authorized = CGPreflightScreenCaptureAccess();
    if (setenv("STOCK_PJ_SCREEN_CAPTURE_AUTHORIZED",
            screen_capture_authorized ? "1" : "0", 1) != 0) {
        fprintf(stderr, "cannot publish screen capture authorization: %s\n",
            strerror(errno));
        return 71;
    }
    fprintf(stdout, "screen_capture_authorized=%s\n",
        screen_capture_authorized ? "true" : "false");
    fflush(stdout);

    if (strcmp(mode, "request-screen-permission") == 0) {
        if (!screen_capture_authorized) {
            screen_capture_authorized = CGRequestScreenCaptureAccess();
        }
        fprintf(stdout, "screen_capture_request_result=%s\n",
            screen_capture_authorized ? "true" : "false");
        fflush(stdout);
        int result = screen_capture_authorized ? 0 : 2;
        int status_result = write_exit_status(run_token, result);
        if (status_result != 0) return status_result;
        return result;
    }

    char parent_pid[32];
    snprintf(parent_pid, sizeof(parent_pid), "%d", getpid());
    char *caffeinate_argv[] = {
        "/usr/bin/caffeinate", "-dimsu", "-w", parent_pid, NULL
    };
    pid_t caffeinate_pid = 0;
    int error = posix_spawn(&caffeinate_pid, caffeinate_argv[0], NULL, NULL,
        caffeinate_argv, environ);
    if (error != 0) {
        fprintf(stderr, "cannot start caffeinate: %s\n", strerror(error));
        return 71;
    }

    char *marketspeed_argv[] = {
        "/usr/bin/open", "-a", "MARKETSPEED", NULL
    };
    int result = spawn_wait(marketspeed_argv[0], marketspeed_argv);
    if (result == 0) sleep(2);

    char *python_argv[] = {
        "/Users/yuki/dev/stock-pj/.venv/bin/python",
        "/Users/yuki/dev/stock-pj/scripts/run_marketspeed_capture.py",
        "--mode", (char *)mode, NULL
    };
    if (result == 0) result = spawn_wait(python_argv[0], python_argv);

    kill(caffeinate_pid, SIGTERM);
    wait_for(caffeinate_pid);
    int status_result = write_exit_status(run_token, result);
    if (status_result != 0) return status_result;
    return result;
}
