/*
 * Sticker decorations for StackChan: sparkles, steam, and "HA HA!".
 *
 * SPDX-License-Identifier: MIT
 */
#include "sticker_decorators.h"
#include <hal/hal.h>
#include <apps/app_home/pi_link.h>
#include <algorithm>
#include <cmath>

using namespace stackchan::avatar;

namespace {

void start_timers(uint32_t destroyAfterMs, uint32_t intervalMs, uint32_t& destroyAt, bool& hasLifetime,
                  uint32_t& nextTick)
{
    uint32_t now = GetHAL().millis();
    if (destroyAfterMs > 0) {
        destroyAt   = now + destroyAfterMs;
        hasLifetime = true;
    }
    nextTick = now + intervalMs;
}

}  // namespace

/* -------------------------------- Sparkles -------------------------------- */

struct SparkleSpec {
    int x;
    int y;
    int radius;
};

// Two stars upper right, one upper left, clear of the eyes (at +-70, -16)
static const SparkleSpec _sparkles[] = {{112, -78, 16}, {138, -44, 9}, {-122, -72, 11}};

SparkleDecorator::SparkleDecorator(lv_obj_t* parent, uint32_t destroyAfterMs, uint32_t animationIntervalMs)
    : _interval_ms(animationIntervalMs)
{
    for (const auto& spec : _sparkles) {
        Star star;
        const float r_out = spec.radius;
        const float r_in  = spec.radius * 0.32f;
        for (int i = 0; i < 8; i++) {
            const float angle = i * 3.14159265f / 4.0f - 3.14159265f / 2.0f;
            const float r     = (i % 2 == 0) ? r_out : r_in;
            // lv_value_precise_t is an integer in this LVGL build
            star.points[i] = {static_cast<lv_value_precise_t>(std::lround(spec.radius + r * std::cos(angle))),
                              static_cast<lv_value_precise_t>(std::lround(spec.radius + r * std::sin(angle)))};
        }
        star.points[8] = star.points[0];
        _stars.push_back(star);
    }
    // Create the LVGL objects after the vector has stopped moving, since lv_line keeps a pointer to the points
    for (size_t i = 0; i < _stars.size(); i++) {
        auto& star = _stars[i];
        star.line  = lv_line_create(parent);
        lv_line_set_points(star.line, star.points.data(), star.points.size());
        lv_obj_set_style_line_width(star.line, 3, 0);
        lv_obj_set_style_line_rounded(star.line, true, 0);
        lv_obj_set_style_line_color(star.line, lv_color_hex(0xFFD54A), 0);
        lv_obj_align(star.line, LV_ALIGN_CENTER, _sparkles[i].x, _sparkles[i].y);
    }
    start_timers(destroyAfterMs, _interval_ms, _destroy_at, _has_lifetime, _next_tick);
}

SparkleDecorator::~SparkleDecorator()
{
    for (auto& star : _stars) {
        if (star.line) {
            lv_obj_delete(star.line);
        }
    }
}

void SparkleDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (_has_lifetime && now >= _destroy_at) {
        requestDestroy();
        return;
    }
    if (_interval_ms == 0 || now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    _frame++;
    // Twinkle: each star dims in turn
    for (size_t i = 0; i < _stars.size(); i++) {
        const bool dim = (_frame % _stars.size()) == i;
        lv_obj_set_style_opa(_stars[i].line, dim ? LV_OPA_30 : LV_OPA_COVER, 0);
    }
}

void SparkleDecorator::setColor(lv_color_t color)
{
    for (auto& star : _stars) {
        lv_obj_set_style_line_color(star.line, color, 0);
    }
}

/* ---------------------------------- Steam --------------------------------- */

static const int _steam_base_x   = -118;
static const int _steam_base_y   = -50;
static const int _steam_rise     = 70;   // pixels a puff rises before it restarts
static const int _steam_frames   = 28;   // frames per rise
static const int _steam_puffs    = 3;

SteamDecorator::SteamDecorator(lv_obj_t* parent, uint32_t destroyAfterMs, uint32_t animationIntervalMs)
    : _interval_ms(animationIntervalMs)
{
    for (int i = 0; i < _steam_puffs; i++) {
        Puff puff;
        puff.obj = lv_obj_create(parent);
        lv_obj_remove_style_all(puff.obj);
        lv_obj_set_size(puff.obj, 18, 18);
        lv_obj_set_style_radius(puff.obj, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_bg_color(puff.obj, lv_color_hex(0xE8EEF2), 0);
        lv_obj_set_style_bg_opa(puff.obj, LV_OPA_COVER, 0);
        lv_obj_remove_flag(puff.obj, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_remove_flag(puff.obj, LV_OBJ_FLAG_SCROLLABLE);
        puff.x   = _steam_base_x + i * 10;
        puff.age = i * (_steam_frames / _steam_puffs);  // stagger the puffs
        _puffs.push_back(puff);
    }
    start_timers(destroyAfterMs, _interval_ms, _destroy_at, _has_lifetime, _next_tick);
    _update();
}

SteamDecorator::~SteamDecorator()
{
    for (auto& puff : _puffs) {
        if (puff.obj) {
            lv_obj_delete(puff.obj);
        }
    }
}

void SteamDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (_has_lifetime && now >= _destroy_at) {
        requestDestroy();
        return;
    }
    if (now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    for (auto& puff : _puffs) {
        puff.age       = (puff.age + 1) % _steam_frames;
        const float t  = static_cast<float>(puff.age) / _steam_frames;  // 0 to 1 over one rise
        const int size = 10 + static_cast<int>(16 * t);                    // puffs grow as they rise
        const int wob  = static_cast<int>(5 * std::sin(t * 6.2831853f));
        lv_obj_set_size(puff.obj, size, size);
        lv_obj_align(puff.obj, LV_ALIGN_CENTER, puff.x + wob, _steam_base_y - static_cast<int>(_steam_rise * t));
        lv_obj_set_style_opa(puff.obj, static_cast<lv_opa_t>(255 * (1.0f - t)), 0);  // and fade out
    }
}

/* -------------------------------- Lightning ------------------------------- */

// A zigzag bolt, drawn from the top; mirrored for the right side
static const lv_point_precise_t _bolt_shape[] = {{14, 0}, {4, 22}, {16, 22}, {2, 50}, {22, 18}, {10, 18}};
static const int _bolt_x                      = 128;
static const int _bolt_y                      = -40;

BoltDecorator::BoltDecorator(lv_obj_t* parent, uint32_t destroyAfterMs, uint32_t animationIntervalMs)
    : _interval_ms(animationIntervalMs)
{
    for (int side = 0; side < 2; side++) {
        Bolt bolt;
        for (int i = 0; i < 6; i++) {
            const auto& p  = _bolt_shape[i];
            bolt.points[i] = {side == 0 ? p.x : 24 - p.x, p.y};
        }
        _bolts.push_back(bolt);
    }
    for (int side = 0; side < 2; side++) {
        auto& bolt = _bolts[side];
        bolt.line  = lv_line_create(parent);
        lv_line_set_points(bolt.line, bolt.points.data(), bolt.points.size());
        lv_obj_set_style_line_width(bolt.line, 4, 0);
        lv_obj_set_style_line_rounded(bolt.line, true, 0);
        lv_obj_set_style_line_color(bolt.line, lv_color_hex(0xFFE14A), 0);
        lv_obj_align(bolt.line, LV_ALIGN_CENTER, side == 0 ? -_bolt_x : _bolt_x, _bolt_y);
    }
    start_timers(destroyAfterMs, _interval_ms, _destroy_at, _has_lifetime, _next_tick);
}

BoltDecorator::~BoltDecorator()
{
    for (auto& bolt : _bolts) {
        if (bolt.line) {
            lv_obj_delete(bolt.line);
        }
    }
}

void BoltDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (_has_lifetime && now >= _destroy_at) {
        requestDestroy();
        return;
    }
    if (_interval_ms == 0 || now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    _frame++;
    // Flicker like a storm: a fixed, uneven pattern per side
    static const bool left_on[]  = {true, false, true, true, false, false, true, false};
    static const bool right_on[] = {false, true, true, false, true, false, false, true};
    const int f                  = _frame % 8;
    lv_obj_set_style_opa(_bolts[0].line, left_on[f] ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
    lv_obj_set_style_opa(_bolts[1].line, right_on[f] ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
}

void BoltDecorator::setColor(lv_color_t color)
{
    for (auto& bolt : _bolts) {
        lv_obj_set_style_line_color(bolt.line, color, 0);
    }
}

/* ---------------------------------- Text ---------------------------------- */

static const int _haha_x = 92;
static const int _haha_y = -86;
static const int _haha_wobble[] = {-90, 0, 90, 0};  // tenths of a degree

TextDecorator::TextDecorator(lv_obj_t* parent, const char* text, uint32_t destroyAfterMs,
                             uint32_t animationIntervalMs)
    : _interval_ms(animationIntervalMs)
{
    _label = lv_label_create(parent);
    lv_label_set_text(_label, text);
    lv_obj_set_style_text_font(_label, &lv_font_montserrat_24, 0);
    lv_obj_set_style_text_color(_label, lv_color_hex(0xFFA000), 0);
    lv_obj_align(_label, LV_ALIGN_CENTER, _haha_x, _haha_y);
    lv_obj_set_style_transform_pivot_x(_label, lv_pct(50), 0);
    lv_obj_set_style_transform_pivot_y(_label, lv_pct(50), 0);
    start_timers(destroyAfterMs, _interval_ms, _destroy_at, _has_lifetime, _next_tick);
}

TextDecorator::~TextDecorator()
{
    if (_label) {
        lv_obj_delete(_label);
    }
}

void TextDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (_has_lifetime && now >= _destroy_at) {
        requestDestroy();
        return;
    }
    if (_interval_ms == 0 || now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    _frame     = (_frame + 1) % 4;
    lv_obj_set_style_transform_rotation(_label, _haha_wobble[_frame], 0);
}

void TextDecorator::setColor(lv_color_t color)
{
    lv_obj_set_style_text_color(_label, color, 0);
}

void TextDecorator::setPosition(int x, int y)
{
    lv_obj_align(_label, LV_ALIGN_CENTER, x, y);
}

/* ----------------------------------- Zzz ---------------------------------- */

static const int _zzz_x       = 96;
static const int _zzz_y       = -40;
static const int _zzz_frames  = 40;  // frames for one letter to drift up and fade
static const lv_font_t* _zzz_fonts[] = {&lv_font_montserrat_16, &lv_font_montserrat_20, &lv_font_montserrat_24};

ZzzDecorator::ZzzDecorator(lv_obj_t* parent, uint32_t destroyAfterMs, uint32_t animationIntervalMs)
    : _interval_ms(animationIntervalMs)
{
    for (int i = 0; i < 3; i++) {
        Letter letter;
        letter.label = lv_label_create(parent);
        lv_label_set_text(letter.label, "Z");
        lv_obj_set_style_text_font(letter.label, _zzz_fonts[i], 0);
        lv_obj_set_style_text_color(letter.label, lv_color_hex(0xB8C8FF), 0);
        letter.age = i * (_zzz_frames / 3);  // stagger so one is always rising
        _letters.push_back(letter);
    }
    start_timers(destroyAfterMs, _interval_ms, _destroy_at, _has_lifetime, _next_tick);
    _next_tick = 0;  // place the letters on the first update
}

ZzzDecorator::~ZzzDecorator()
{
    for (auto& letter : _letters) {
        if (letter.label) {
            lv_obj_delete(letter.label);
        }
    }
}

void ZzzDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (_has_lifetime && now >= _destroy_at) {
        requestDestroy();
        return;
    }
    if (now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    for (auto& letter : _letters) {
        letter.age    = (letter.age + 1) % _zzz_frames;
        const float t = static_cast<float>(letter.age) / _zzz_frames;
        // Drift up and to the right, swaying a little, growing as it goes
        const int x = _zzz_x + static_cast<int>(28 * t + 6 * std::sin(t * 9.42f));
        const int y = _zzz_y - static_cast<int>(70 * t);
        lv_obj_align(letter.label, LV_ALIGN_CENTER, x, y);
        const float fade = t < 0.2f ? t / 0.2f : 1.0f - (t - 0.2f) / 0.8f;
        lv_obj_set_style_opa(letter.label, static_cast<lv_opa_t>(255 * fade), 0);
    }
}

/* ------------------------------ String lights ----------------------------- */

static const int _strand_left   = -150;
static const int _strand_right  = 150;
static const int _strand_top    = -112;  // where the wire hangs from (screen center is 0, top edge is -120)
static const int _strand_sag    = 22;    // how far the middle droops
static const int _strand_bulbs  = 9;

static int strand_y(float u)  // u from 0 (left) to 1 (right)
{
    const float s = 2.0f * u - 1.0f;
    return _strand_top + static_cast<int>(_strand_sag * (1.0f - s * s));
}

StringLightsDecorator::StringLightsDecorator(lv_obj_t* parent, uint32_t destroyAfterMs, uint32_t animationIntervalMs)
    : _interval_ms(animationIntervalMs)
{
    // The wire: points relative to its own top-left, placed so its left end sits at (_strand_left, _strand_top)
    for (int i = 0; i < kWirePoints; i++) {
        const float u    = static_cast<float>(i) / (kWirePoints - 1);
        const int x      = static_cast<int>(u * (_strand_right - _strand_left));
        _wire_points[i]  = {static_cast<lv_value_precise_t>(x),
                            static_cast<lv_value_precise_t>(strand_y(u) - _strand_top)};
    }
    _wire = lv_line_create(parent);
    lv_line_set_points(_wire, _wire_points.data(), _wire_points.size());
    lv_obj_set_style_line_width(_wire, 2, 0);
    lv_obj_set_style_line_color(_wire, lv_color_hex(0x5A6068), 0);
    lv_obj_align(_wire, LV_ALIGN_TOP_LEFT, 160 + _strand_left, 120 + _strand_top);

    // The bulbs hang just below the wire
    for (int i = 0; i < _strand_bulbs; i++) {
        const float u = (i + 0.5f) / _strand_bulbs;
        const int x   = _strand_left + static_cast<int>(u * (_strand_right - _strand_left));
        lv_obj_t* bulb = lv_obj_create(parent);
        lv_obj_remove_style_all(bulb);
        lv_obj_set_size(bulb, 10, 14);
        lv_obj_set_style_radius(bulb, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_bg_opa(bulb, LV_OPA_COVER, 0);
        lv_obj_set_style_bg_color(bulb, lv_color_hex(0xFFD54A), 0);
        lv_obj_remove_flag(bulb, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_remove_flag(bulb, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_align(bulb, LV_ALIGN_CENTER, x, strand_y(u) + 9);
        _bulbs.push_back(bulb);
    }
    start_timers(destroyAfterMs, _interval_ms, _destroy_at, _has_lifetime, _next_tick);
}

StringLightsDecorator::~StringLightsDecorator()
{
    for (auto* bulb : _bulbs) {
        lv_obj_delete(bulb);
    }
    if (_wire) {
        lv_obj_delete(_wire);
    }
}

void StringLightsDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (_has_lifetime && now >= _destroy_at) {
        requestDestroy();
        return;
    }
    if (_interval_ms == 0 || now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    _frame++;
    // A slow chase: every third bulb is bright, the others glow softly, and the pattern walks along the strand
    static const lv_opa_t levels[] = {LV_OPA_COVER, LV_OPA_60, LV_OPA_40};
    for (int i = 0; i < static_cast<int>(_bulbs.size()); i++) {
        lv_obj_set_style_opa(_bulbs[i], levels[(i + _frame) % 3], 0);
    }
}

void StringLightsDecorator::setColor(lv_color_t color)
{
    for (auto* bulb : _bulbs) {
        lv_obj_set_style_bg_color(bulb, color, 0);
    }
}

/* ---------------------------------- Meter --------------------------------- */

static const int _meter_w      = 78;   // battery body, outside size
static const int _meter_h      = 30;
static const int _meter_border = 3;
static const int _meter_pad    = 3;    // gap between the border and the fill
static const int _meter_x      = 0;
static const int _meter_y      = -92;

MeterDecorator::MeterDecorator(lv_obj_t* parent, int fromLevel, int toLevel, bool rainbow,
                               uint32_t animationIntervalMs)
    : _rainbow(rainbow), _interval_ms(animationIntervalMs)
{
    _level  = std::max(0, std::min(100, fromLevel));
    _target = std::max(0, std::min(100, toLevel));

    _body = lv_obj_create(parent);
    lv_obj_remove_style_all(_body);
    lv_obj_set_size(_body, _meter_w, _meter_h);
    lv_obj_set_style_border_width(_body, _meter_border, 0);
    lv_obj_set_style_border_color(_body, lv_color_hex(0xFFFFFF), 0);
    lv_obj_set_style_border_opa(_body, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(_body, 6, 0);
    lv_obj_remove_flag(_body, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_remove_flag(_body, LV_OBJ_FLAG_SCROLLABLE);

    _tip = lv_obj_create(parent);
    lv_obj_remove_style_all(_tip);
    lv_obj_set_size(_tip, 6, 12);
    lv_obj_set_style_bg_color(_tip, lv_color_hex(0xFFFFFF), 0);
    lv_obj_set_style_bg_opa(_tip, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(_tip, 2, 0);
    lv_obj_remove_flag(_tip, LV_OBJ_FLAG_CLICKABLE);

    _fill = lv_obj_create(_body);
    lv_obj_remove_style_all(_fill);
    lv_obj_set_style_bg_color(_fill, lv_color_hex(0x30D030), 0);
    lv_obj_set_style_bg_opa(_fill, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(_fill, 3, 0);
    lv_obj_remove_flag(_fill, LV_OBJ_FLAG_CLICKABLE);

    if (_rainbow) {
        // Five colored blocks that fill in order, red first
        static const uint32_t colors[] = {0xFF2020, 0xFF8C00, 0xFFE000, 0x30D030, 0x3070FF};
        for (uint32_t color : colors) {
            lv_obj_t* seg = lv_obj_create(_body);
            lv_obj_remove_style_all(seg);
            lv_obj_set_style_bg_color(seg, lv_color_hex(color), 0);
            lv_obj_set_style_bg_opa(seg, LV_OPA_COVER, 0);
            lv_obj_set_style_radius(seg, 2, 0);
            lv_obj_remove_flag(seg, LV_OBJ_FLAG_CLICKABLE);
            _segments.push_back(seg);
        }
        lv_obj_add_flag(_fill, LV_OBJ_FLAG_HIDDEN);
    }

    setPosition(_meter_x, _meter_y);
    draw();
    _next_tick = GetHAL().millis() + 250;  // show the old level for a moment, then fill
}

MeterDecorator::~MeterDecorator()
{
    if (_tip) {
        lv_obj_delete(_tip);
    }
    if (_body) {
        lv_obj_delete(_body);  // deletes the fill too
    }
}

void MeterDecorator::setPosition(int x, int y)
{
    lv_obj_align(_body, LV_ALIGN_CENTER, x, y);
    lv_obj_align(_tip, LV_ALIGN_CENTER, x + _meter_w / 2 + 3, y);
}

void MeterDecorator::setColor(lv_color_t color)
{
    lv_obj_set_style_bg_color(_fill, color, 0);
}

void MeterDecorator::draw()
{
    const int inner = _meter_w - 2 * (_meter_border + _meter_pad);
    if (_rainbow) {
        const int n      = static_cast<int>(_segments.size());
        const int gap    = 2;
        const int seg_w  = (inner - gap * (n - 1)) / n;
        const int seg_h  = _meter_h - 2 * (_meter_border + _meter_pad);
        const float span = 100.0f / n;
        for (int i = 0; i < n; i++) {
            const float part = std::max(0.0f, std::min(1.0f, (_level - i * span) / span));
            const int w      = static_cast<int>(seg_w * part);
            lv_obj_set_pos(_segments[i], _meter_pad + i * (seg_w + gap), _meter_pad);
            lv_obj_set_size(_segments[i], std::max(w, 1), seg_h);
            lv_obj_set_style_opa(_segments[i], w > 0 ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
        }
        return;
    }
    const int width = static_cast<int>(inner * _level / 100.0f);
    lv_obj_set_size(_fill, std::max(width, 1), _meter_h - 2 * (_meter_border + _meter_pad));
    lv_obj_set_pos(_fill, _meter_pad, _meter_pad);
    lv_obj_set_style_opa(_fill, width > 0 ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
}

void MeterDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (now < _next_tick || static_cast<int>(_level) == _target) {
        return;
    }
    _next_tick = now + _interval_ms;
    // Fill (or drain) a little each tick, so it visibly charges up
    const float step = 1.5f;
    if (_level < _target) {
        _level = std::min<float>(_target, _level + step);
    } else {
        _level = std::max<float>(_target, _level - step);
    }
    draw();
}

/* ---------------------------------- Smile --------------------------------- */

static const int _smile_w = 96;   // width of the smile
static const int _smile_d = 26;   // how deep the curve dips
static const int _smile_x = 0;
static const int _smile_y = 34;   // the mouth sits at (0, 26); the curve's middle lands just below it

SmileDecorator::SmileDecorator(lv_obj_t* parent)
{
    for (int i = 0; i < kPoints; i++) {
        const float s = 2.0f * i / (kPoints - 1) - 1.0f;  // -1 .. 1 across the smile
        _points[i]    = {static_cast<lv_value_precise_t>(std::lround((s + 1.0f) * _smile_w / 2)),
                         static_cast<lv_value_precise_t>(std::lround(_smile_d * (1.0f - s * s)))};
    }
    _line = lv_line_create(parent);
    lv_line_set_points(_line, _points.data(), _points.size());
    lv_obj_set_style_line_width(_line, 8, 0);
    lv_obj_set_style_line_rounded(_line, true, 0);
    lv_obj_set_style_line_color(_line, lv_color_hex(0xFFFFFF), 0);
    setPosition(_smile_x, _smile_y);
}

SmileDecorator::~SmileDecorator()
{
    if (_line) {
        lv_obj_delete(_line);
    }
}

void SmileDecorator::setPosition(int x, int y)
{
    lv_obj_align(_line, LV_ALIGN_CENTER, x, y);
}

void SmileDecorator::setColor(lv_color_t color)
{
    lv_obj_set_style_line_color(_line, color, 0);
}

/* ---------------------------------- Wave ---------------------------------- */

static const int _wave_w = 120;  // across the mouth area
static const int _wave_h = 34;   // tallest swing at full loudness
static const int _wave_x = 0;
static const int _wave_y = 30;

WaveDecorator::WaveDecorator(lv_obj_t* parent, uint32_t animationIntervalMs) : _interval_ms(animationIntervalMs)
{
    for (int i = 0; i < kPoints; i++) {
        _points[i] = {static_cast<lv_value_precise_t>(i * _wave_w / (kPoints - 1)),
                      static_cast<lv_value_precise_t>(_wave_h / 2)};
    }
    _line = lv_line_create(parent);
    lv_line_set_points(_line, _points.data(), _points.size());
    lv_obj_set_style_line_width(_line, 4, 0);
    lv_obj_set_style_line_rounded(_line, true, 0);
    lv_obj_set_style_line_color(_line, lv_color_hex(0x40E0FF), 0);
    lv_obj_align(_line, LV_ALIGN_CENTER, _wave_x, _wave_y);
}

WaveDecorator::~WaveDecorator()
{
    if (_line) {
        lv_obj_delete(_line);
    }
}

void WaveDecorator::_update()
{
    uint32_t now = GetHAL().millis();
    if (now < _next_tick) {
        return;
    }
    _next_tick = now + _interval_ms;
    // Follow the loudness of what is playing, quickly up and slowly down, like a scope with persistence
    const float target = PiLink::get().speaking() ? PiLink::get().speechLevel() : 0.0f;
    _level             = target > _level ? target : _level * 0.85f + target * 0.15f;
    _phase += 0.9f;
    const float idle = 0.06f;  // a faint hum on the line when silent
    const float amp  = (idle + _level) * (_wave_h / 2);
    for (int i = 0; i < kPoints; i++) {
        const float u      = static_cast<float>(i) / (kPoints - 1);
        const float window = std::sin(3.14159265f * u);  // pinned at both ends
        const float y      = std::sin(u * 18.0f + _phase) * 0.7f + std::sin(u * 41.0f - _phase * 1.7f) * 0.3f;
        _points[i].y       = static_cast<lv_value_precise_t>(std::lround(_wave_h / 2 + amp * window * y));
    }
    lv_line_set_points(_line, _points.data(), _points.size());
}

void WaveDecorator::setColor(lv_color_t color)
{
    lv_obj_set_style_line_color(_line, color, 0);
}
