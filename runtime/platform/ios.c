// iOS (docs/ios.md): the data root, the folder the runtime takes for the one beside its executable.
//
// The runtime finds its files next to astralchain (the exefs and romfs folders, romfs-index.bin, lang, the shader and
// pipeline caches, astralchain.ini) and writes there too (logs, the profile, new shaders, settings). An iOS app's bundle
// is read-only and moves with every install, so the folder is the app's Documents instead, which the Files app shows
// (Info.plist UIFileSharingEnabled): plat_exe_path names <Documents>/astralchain. At each launch, before anything
// reads a path, every entry of the bundle's game folder (tools/package_ios.py) gets a symbolic link in Documents,
// renewed when it points into an older install. What the runtime writes replaces a link (the atomic writes rename
// over it) or is a new file, and an entry that is already a real file or folder is left alone (the RomFS copied into
// Documents beside an app built without it: package_ios.py --no-romfs). shader-cache is a real folder with a link per
// bundled file, as new translations are written into it.
#include <TargetConditionals.h>
#if TARGET_OS_IPHONE
#include <dirent.h>
#include <errno.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "platform.h"

static char root[PATH_MAX];

const char *plat_ios_root(void) { return root[0] ? root : NULL; }

// dst becomes a link to src unless it is a real file or folder already.
static void link_entry(const char *src, const char *dst) {
    struct stat st;
    if (!lstat(dst, &st)) {
        if (!S_ISLNK(st.st_mode)) return;
        char was[PATH_MAX];
        ssize_t n = readlink(dst, was, sizeof was - 1);
        if (n >= 0 && (size_t)n == strlen(src) && !memcmp(was, src, (size_t)n)) return;
        unlink(dst);
    }
    if (symlink(src, dst)) fprintf(stderr, "ios: cannot link %s to %s (%s)\n", dst, src, strerror(errno));
}

static void link_dir(const char *src, const char *dst, int depth) {
    DIR *d = opendir(src);
    if (!d) return;
    for (struct dirent *e; (e = readdir(d));) {
        if (e->d_name[0] == '.' && (!e->d_name[1] || (e->d_name[1] == '.' && !e->d_name[2]))) continue;
        char s[PATH_MAX], t[PATH_MAX];
        snprintf(s, sizeof s, "%s/%s", src, e->d_name);
        snprintf(t, sizeof t, "%s/%s", dst, e->d_name);
        if (!depth && !strcmp(e->d_name, "shader-cache") && e->d_type == DT_DIR) {
            struct stat st;
            if (!lstat(t, &st) && S_ISLNK(st.st_mode)) unlink(t);
            mkdir(t, 0755);
            link_dir(s, t, depth + 1);
        } else {
            link_entry(s, t);
        }
    }
    closedir(d);
}

// Links into an older install whose entry this one does not have (the RomFS of an app built with it, before the
// RomFS was copied into Documents) point nowhere: they go, so a real file can take the name.
static void prune_dangling(const char *dir) {
    DIR *d = opendir(dir);
    if (!d) return;
    for (struct dirent *e; (e = readdir(d));) {
        char p[PATH_MAX];
        struct stat st;
        snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        if (e->d_type == DT_LNK && stat(p, &st)) unlink(p);
    }
    closedir(d);
}

int plat_ios_prepare(void) {
    const char *home = getenv("HOME");
    char raw[PATH_MAX], exe[PATH_MAX];
    uint32_t n = sizeof raw;
    if (!home || _NSGetExecutablePath(raw, &n) || !realpath(raw, exe)) return 0;
    snprintf(root, sizeof root, "%s/Documents", home);
    mkdir(root, 0755);
    char profile[PATH_MAX];   // the saves: main.c takes a profile folder beside the exe when there is one
    snprintf(profile, sizeof profile, "%s/profile", root);
    mkdir(profile, 0755);
    char *slash = strrchr(exe, '/');
    if (!slash) return 0;
    snprintf(slash, sizeof exe - (size_t)(slash - exe), "/game");
    link_dir(exe, root, 0);
    prune_dangling(root);
    return 1;
}
#endif
