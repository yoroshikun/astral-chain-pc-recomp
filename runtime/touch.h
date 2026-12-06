// On-screen controls for touch screens (touch.c): a Switch controller drawn over the game, for iPhone and iPad
// (docs/ios.md). Setting touch_controls (AC_TOUCH_CONTROLS): auto (default: on iOS while no gamepad is connected), 1
// (always), 0 (never).
//
// The window thread hands every finger to touch_finger, in coordinates normalised to the window (0..1); the poll
// (input.c poll_merged) ORs the held buttons into the pad's and takes a touch stick when it is tilted further than
// the pad's; the menu's overlay (ui/menu.cpp) draws the controls with touch_layout. While the in-game menu is open
// fingers go to the menu as its mouse instead (gfx_window_sdl.c).
#pragma once
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

int touch_active(void);   // the controls are shown and read now (setting, a gamepad connected)
// A finger went down (down 1), moved (down 1 again) or lifted (down 0). x, y in 0..1 of the window, aspect = w / h.
void touch_finger(uint64_t id, float x, float y, float aspect, int down);
void touch_release_all(void);   // the menu opened or the app went to the background: nothing stays held
// What the fingers hold: button bits (input_map.h B_*) and the sticks, -32767..32767 with up positive. 0 when inactive.
int touch_read(uint64_t *buttons, int32_t sl[2], int32_t sr[2]);

// The controls' shapes for drawing, in pixels of a w x h target.
enum { TOUCH_CIRCLE, TOUCH_STICK };
typedef struct {
    int kind;
    float x, y, r;           // centre and radius; a stick: its base
    float kx, ky;            // a stick: where its knob is now
    int pressed;
    const char *label;
} TouchShape;
int touch_layout(float w, float h, TouchShape *out, int max);

#ifdef __cplusplus
}
#endif
