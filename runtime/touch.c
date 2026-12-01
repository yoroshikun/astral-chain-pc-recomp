// On-screen controls (touch.h). The layout is in units of the window's height with x from 0 to the aspect ratio, so
// it keeps its shape on any screen: the left stick and the D-pad on the left, the face buttons and the right stick
// (the camera) on the right, the shoulder buttons in the top corners, Minus, Plus and the menu at the top centre.
// A finger belongs to what it went down on until it lifts: a stick follows it (tilted fully at its rim), a button
// stays held. A finger that lands near a stick but outside every button takes the stick.
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "cfg.h"
#include "input.h"
#include "input_map.h"
#include "touch.h"
#include "ui/menu.h"
#include "platform/platform.h"

#ifdef __APPLE__
#include <TargetConditionals.h>
#endif

enum { MENU_BTN = 100 };   // not a pad button: opens the in-game menu
typedef struct { int bit; float x, y, r; const char *label; int right; } Button;   // x from the right edge when right

// Offsets from the screen edges leave the rounded corners and the camera housing alone.
static const Button buttons[] = {
    {B_ZL, 0.16f, 0.10f, 0.075f, "ZL", 0},   {B_L, 0.36f, 0.10f, 0.075f, "L", 0},
    {B_ZR, 0.16f, 0.10f, 0.075f, "ZR", 1},   {B_R, 0.36f, 0.10f, 0.075f, "R", 1},
    {B_MINUS, -0.14f, 0.08f, 0.05f, "-", 2}, {MENU_BTN, 0.0f, 0.08f, 0.05f, "=", 2},
    {B_PLUS, 0.14f, 0.08f, 0.05f, "+", 2},
    {B_X, 0.30f, 0.40f, 0.075f, "X", 1},     {B_A, 0.17f, 0.53f, 0.075f, "A", 1},
    {B_B, 0.30f, 0.66f, 0.075f, "B", 1},     {B_Y, 0.43f, 0.53f, 0.075f, "Y", 1},
    {B_UP, 0.62f, 0.70f, 0.055f, "^", 0},    {B_DOWN, 0.62f, 0.90f, 0.055f, "v", 0},
    {B_LEFT, 0.52f, 0.80f, 0.055f, "<", 0},  {B_RIGHT, 0.72f, 0.80f, 0.055f, ">", 0},
    {B_STICK_L, 0.14f, 0.44f, 0.05f, "L3", 0}, {B_STICK_R, 0.70f, 0.56f, 0.05f, "R3", 1},
};
#define NBTN ((int)(sizeof buttons / sizeof *buttons))
typedef struct { float x, y, r, grab; int right; } Stick;
static const Stick sticks[2] = {{0.30f, 0.72f, 0.15f, 0.30f, 0}, {0.62f, 0.80f, 0.12f, 0.20f, 1}};

#define MAXF 10
typedef struct { uint64_t id; int on, what; float x, y; } Finger;   // what: button index, or -1 / -2 for a stick
static Finger fingers[MAXF];
static float g_aspect = 16.0f / 9.0f;
static PlatMutex lock = PLAT_MUTEX_INIT;

static float pos_x(float x, int right) { return right == 1 ? g_aspect - x : right == 2 ? g_aspect / 2 + x : x; }

int touch_active(void) {
    const char *v = cfg_get("AC_TOUCH_CONTROLS");
    if (v && !strcmp(v, "1")) return 1;
    if (v && !strcmp(v, "0")) return 0;
#if TARGET_OS_IPHONE
    return !input_pad_connected();
#else
    return 0;
#endif
}

static int hit(float x, float y) {
    for (int i = 0; i < NBTN; i++) {
        float dx = x - pos_x(buttons[i].x, buttons[i].right), dy = y - buttons[i].y, r = buttons[i].r * 1.25f;
        if (dx * dx + dy * dy <= r * r) return i;
    }
    for (int s = 0; s < 2; s++) {
        float dx = x - pos_x(sticks[s].x, sticks[s].right), dy = y - sticks[s].y;
        if (dx * dx + dy * dy <= sticks[s].grab * sticks[s].grab) return -1 - s;
    }
    return -100;
}

void touch_finger(uint64_t id, float x, float y, float aspect, int down) {
    if (aspect > 0.1f) g_aspect = aspect;
    x *= g_aspect;
    int menu = 0;
    plat_mutex_lock(&lock);
    int i = 0;
    while (i < MAXF && !(fingers[i].on && fingers[i].id == id)) i++;
    if (i == MAXF && down) {   // a new finger: what it lands on
        int what = hit(x, y);
        for (i = 0; i < MAXF && fingers[i].on; i++) {}
        if (i < MAXF && what != -100) {
            fingers[i] = (Finger){id, 1, what, x, y};
            menu = what >= 0 && buttons[what].bit == MENU_BTN;
        }
    } else if (i < MAXF) {
        fingers[i].x = x, fingers[i].y = y;
        if (!down) fingers[i].on = 0;
    }
    plat_mutex_unlock(&lock);
    if (menu) menu_toggle();
}

void touch_release_all(void) {
    plat_mutex_lock(&lock);
    memset(fingers, 0, sizeof fingers);
    plat_mutex_unlock(&lock);
}

// A stick's tilt from its finger, -1..1 with up positive.
static void stick_of(int s, float fx, float fy, float *ox, float *oy) {
    float dx = (fx - pos_x(sticks[s].x, sticks[s].right)) / sticks[s].r;
    float dy = (sticks[s].y - fy) / sticks[s].r;
    float m = sqrtf(dx * dx + dy * dy);
    if (m > 1) dx /= m, dy /= m;
    *ox = dx, *oy = dy;
}

int touch_read(uint64_t *b, int32_t sl[2], int32_t sr[2]) {
    if (!touch_active()) return 0;
    plat_mutex_lock(&lock);
    for (int i = 0; i < MAXF; i++) {
        if (!fingers[i].on) continue;
        int w = fingers[i].what;
        if (w >= 0) {
            if (buttons[w].bit != MENU_BTN) *b |= 1ull << buttons[w].bit;
            continue;
        }
        float x, y;
        stick_of(-1 - w, fingers[i].x, fingers[i].y, &x, &y);
        int32_t *o = w == -1 ? sl : sr;
        int32_t vx = (int32_t)(x * 32767), vy = (int32_t)(y * 32767);
        if ((int64_t)vx * vx + (int64_t)vy * vy > (int64_t)o[0] * o[0] + (int64_t)o[1] * o[1]) o[0] = vx, o[1] = vy;
    }
    plat_mutex_unlock(&lock);
    return 1;
}

int touch_layout(float w, float h, TouchShape *out, int max) {
    int n = 0;
    float k = h, aspect = w / h;
    plat_mutex_lock(&lock);
    g_aspect = aspect;
    for (int s = 0; s < 2 && n < max; s++) {
        float cx = pos_x(sticks[s].x, sticks[s].right), cy = sticks[s].y, kx = cx, ky = cy;
        for (int i = 0; i < MAXF; i++)
            if (fingers[i].on && fingers[i].what == -1 - s) {
                float x, y;
                stick_of(s, fingers[i].x, fingers[i].y, &x, &y);
                kx = cx + x * sticks[s].r, ky = cy - y * sticks[s].r;
            }
        out[n++] = (TouchShape){TOUCH_STICK, cx * k, cy * k, sticks[s].r * k, kx * k, ky * k, kx != cx || ky != cy, NULL};
    }
    for (int b = 0; b < NBTN && n < max; b++) {
        int pressed = 0;
        for (int i = 0; i < MAXF; i++) pressed |= fingers[i].on && fingers[i].what == b;
        out[n++] = (TouchShape){TOUCH_CIRCLE, pos_x(buttons[b].x, buttons[b].right) * k, buttons[b].y * k,
                                buttons[b].r * k, 0, 0, pressed, buttons[b].label};
    }
    plat_mutex_unlock(&lock);
    return n;
}
