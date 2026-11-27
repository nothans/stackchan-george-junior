/*
 * Sticker decorations for StackChan: sparkles, steam, and "HA HA!".
 * Drawn with LVGL primitives so they need no image assets.
 * Positions are offsets from the screen center (320 x 240), like the stock decorators.
 *
 * SPDX-License-Identifier: MIT
 */
#pragma once
#include "../avatar/decorator.h"
#include <lvgl.h>
#include <array>
#include <cstdint>
#include <vector>

namespace stackchan::avatar {

/** Four-point stars that twinkle (the happy and excited stickers). */
class SparkleDecorator : public Decorator {
public:
    SparkleDecorator(lv_obj_t* parent, uint32_t destroyAfterMs = 0, uint32_t animationIntervalMs = 350);
    ~SparkleDecorator();

    void _update() override;
    void setColor(lv_color_t color);

private:
    struct Star {
        lv_obj_t* line = nullptr;
        std::array<lv_point_precise_t, 9> points{};
    };
    std::vector<Star> _stars;
    uint32_t _destroy_at          = 0;
    uint32_t _next_tick           = 0;
    uint32_t _interval_ms         = 0;
    bool _has_lifetime            = false;
    int _frame                    = 0;
};

/** Puffs of steam rising from the top of the head (the kettle sticker). */
class SteamDecorator : public Decorator {
public:
    SteamDecorator(lv_obj_t* parent, uint32_t destroyAfterMs = 0, uint32_t animationIntervalMs = 60);
    ~SteamDecorator();

    void _update() override;

private:
    struct Puff {
        lv_obj_t* obj = nullptr;
        int x         = 0;
        int age       = 0;  // frames since this puff started rising
    };
    std::vector<Puff> _puffs;
    uint32_t _destroy_at  = 0;
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    bool _has_lifetime    = false;
};

/** Lightning bolts on both sides of the face that flicker ("It's alive!"). */
class BoltDecorator : public Decorator {
public:
    BoltDecorator(lv_obj_t* parent, uint32_t destroyAfterMs = 0, uint32_t animationIntervalMs = 90);
    ~BoltDecorator();

    void _update() override;
    void setColor(lv_color_t color);

private:
    struct Bolt {
        lv_obj_t* line = nullptr;
        std::array<lv_point_precise_t, 6> points{};
    };
    std::vector<Bolt> _bolts;
    uint32_t _destroy_at  = 0;
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    bool _has_lifetime    = false;
    int _frame            = 0;
};

/** "Z z z" drifting up while StackChan sleeps (the goodnight reaction). */
class ZzzDecorator : public Decorator {
public:
    ZzzDecorator(lv_obj_t* parent, uint32_t destroyAfterMs = 0, uint32_t animationIntervalMs = 70);
    ~ZzzDecorator();

    void _update() override;

private:
    struct Letter {
        lv_obj_t* label = nullptr;
        int age         = 0;
    };
    std::vector<Letter> _letters;
    uint32_t _destroy_at  = 0;
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    bool _has_lifetime    = false;
};

/** A strand of holiday string lights draped across the top of the screen, twinkling in one color (CheerLights). */
class StringLightsDecorator : public Decorator {
public:
    StringLightsDecorator(lv_obj_t* parent, uint32_t destroyAfterMs = 0, uint32_t animationIntervalMs = 220);
    ~StringLightsDecorator();

    void _update() override;
    void setColor(lv_color_t color);

private:
    static constexpr int kWirePoints = 17;
    lv_obj_t* _wire = nullptr;
    std::array<lv_point_precise_t, kWirePoints> _wire_points{};
    std::vector<lv_obj_t*> _bulbs;
    uint32_t _destroy_at  = 0;
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    bool _has_lifetime    = false;
    int _frame            = 0;
};

/** A battery that fills from one level to another: the engagement meter. */
class MeterDecorator : public Decorator {
public:
    MeterDecorator(lv_obj_t* parent, int fromLevel, int toLevel, bool rainbow = false,
                   uint32_t animationIntervalMs = 30);
    ~MeterDecorator();

    void _update() override;

    using Element::setPosition;

    void setPosition(int x, int y);
    void setColor(lv_color_t color);

private:
    lv_obj_t* _body = nullptr;
    lv_obj_t* _tip  = nullptr;
    lv_obj_t* _fill = nullptr;
    std::vector<lv_obj_t*> _segments;  // rainbow mode: red, orange, yellow, green, blue
    bool _rainbow   = false;
    float _level    = 0;
    int _target     = 0;
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    void draw();
};

/** A big curved smile where the mouth goes; hide the mouth ("visible": false) while it shows. */
class SmileDecorator : public Decorator {
public:
    SmileDecorator(lv_obj_t* parent);
    ~SmileDecorator();

    void _update() override {}

    using Element::setPosition;

    void setPosition(int x, int y);
    void setColor(lv_color_t color);

private:
    static constexpr int kPoints = 15;
    lv_obj_t* _line = nullptr;
    std::array<lv_point_precise_t, kPoints> _points{};
};

/** An oscilloscope trace where the mouth goes, moving with the speech that is playing (JARVIS). */
class WaveDecorator : public Decorator {
public:
    WaveDecorator(lv_obj_t* parent, uint32_t animationIntervalMs = 33);
    ~WaveDecorator();

    void _update() override;
    void setColor(lv_color_t color);

private:
    static constexpr int kPoints = 41;
    lv_obj_t* _line = nullptr;
    std::array<lv_point_precise_t, kPoints> _points{};
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    float _phase          = 0;
    float _level          = 0;
};

/** Words that wobble above the face: "HA HA!" for the laughing sticker, or any text. */
class TextDecorator : public Decorator {
public:
    TextDecorator(lv_obj_t* parent, const char* text = "HA HA!", uint32_t destroyAfterMs = 0,
                  uint32_t animationIntervalMs = 180);
    ~TextDecorator();

    void _update() override;

    using Element::setPosition;

    void setPosition(int x, int y);
    void setColor(lv_color_t color);

private:
    lv_obj_t* _label      = nullptr;
    uint32_t _destroy_at  = 0;
    uint32_t _next_tick   = 0;
    uint32_t _interval_ms = 0;
    bool _has_lifetime    = false;
    int _frame            = 0;
};

}  // namespace stackchan::avatar
