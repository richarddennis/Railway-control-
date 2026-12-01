"""Locomotive physics: acceleration / braking curves, momentum, gradients,
load effects, decoder speed steps and OO-gauge scale-speed conversion.

All speeds are model millimetres per second; accelerations mm/s^2.  Scale
speeds are converted with :mod:`app.core.models` helpers.
"""
from __future__ import annotations

from .models import LocoProfile, Train, mm_s_to_scale_mph


def step_to_target_speed(profile: LocoProfile, step: int) -> float:
    """Map a DCC speed step to a target model speed (mm/s).

    DCC semantics: step 0 = stop, step 1 = emergency stop (treated as stop
    here), steps 2..N-1 span the speed range, top step = maximum speed.
    """
    if step <= 1:
        return 0.0
    top = max(profile.speed_steps - 1, 2)
    s = min(step, top)
    frac = (s - 1) / (top - 1)
    frac = frac ** 1.1                 # slight low-end compression: realistic crawl
    return profile.max_speed_mm_s() * frac


def effective_accel(profile: LocoProfile, train: Train) -> float:
    """Tractive acceleration limited by train load (heavier = slower)."""
    load_penalty = 1.0 / (1.0 + 1.5 * max(train.load_factor, 0.0))
    return profile.accel_rate * profile.momentum * load_penalty


def effective_brake(profile: LocoProfile, train: Train) -> float:
    load_penalty = 1.0 / (1.0 + 0.8 * max(train.load_factor, 0.0))
    return profile.brake_rate * load_penalty


def gradient_accel(gradient_permille: float) -> float:
    """Acceleration contribution from gradient (model-scaled).

    Uses scaled-down gravity so momentum feels right at 1:76: a 1 in 100
    grade produces roughly 1.3 mm/s^2 — noticeable but not overwhelming.
    """
    g_model = 9810.0 / 76.0 * 0.1   # tuned scale gravity, mm/s^2
    return -g_model * (gradient_permille / 1000.0)


ROLLING_RESISTANCE = 0.15   # mm/s^2 baseline drag


def physics_step(profile: LocoProfile, train: Train, dt: float,
                 gradient_permille: float = 0.0) -> float:
    """Advance the train's speed by dt seconds; returns distance moved (mm).

    Speed never changes instantaneously: it slews toward the throttle target
    at the configured accel/brake rates, adjusted for load and gradient.
    """
    target = step_to_target_speed(profile, train.throttle_step)
    v = train.speed_mm_s

    if train.estop:
        v = max(0.0, v - profile.estop_rate * dt)
    elif v < target:
        a = effective_accel(profile, train) + gradient_accel(gradient_permille)
        a = max(a, 0.2)  # always some tractive effort available
        v = min(target, v + a * dt)
    elif v > target:
        # service braking + gradient + resistance
        decel = effective_brake(profile, train) - gradient_accel(gradient_permille)
        if target > 0:
            decel = max(decel, ROLLING_RESISTANCE)
        v = max(target, v - max(decel, 0.05) * dt)

    # rolling resistance bleeds speed on coast (target 0 handled above)
    if target == 0 and not train.estop and v > 0:
        pass  # brake curve already driving to zero

    dist = v * dt
    train.speed_mm_s = v
    return dist


def scale_speed_mph(train: Train) -> float:
    return mm_s_to_scale_mph(train.speed_mm_s)


def stopping_distance_mm(profile: LocoProfile, train: Train,
                         emergency: bool = False) -> float:
    """Analytical stopping distance from current speed (mm)."""
    v = train.speed_mm_s
    rate = profile.estop_rate if emergency else effective_brake(profile, train)
    if rate <= 0:
        return float("inf")
    return v * v / (2 * rate)
