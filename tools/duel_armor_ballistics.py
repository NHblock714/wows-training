"""Estimate AP penetration bands from native WoWS projectile characteristics."""
from functools import lru_cache
import math


BAND_RANGES_KM = {'near': 5, 'mid': 10, 'far': 15}


def flight_sample(muzzle_speed, drag, distance, pitch):
    """Integrate a 2D flight to the requested horizontal range in game metres."""
    x = y = 0.
    vx, vy = muzzle_speed * math.cos(pitch), muzzle_speed * math.sin(pitch)
    dt = .16

    def acceleration(y, vx, vy):
        density = 1.225 * (1 - 2.25577e-5 * max(0, y)) ** 4.25588
        scale = -drag * density * math.hypot(vx, vy)
        return vx * scale, vy * scale - 9.8

    for _ in range(1000):
        ax, ay = acceleration(y, vx, vy)
        half_vx, half_vy = vx + ax * dt / 2, vy + ay * dt / 2
        ax, ay = acceleration(y + vy * dt / 2, half_vx, half_vy)
        next_x, next_y = x + half_vx * dt, y + half_vy * dt
        next_vx, next_vy = vx + ax * dt, vy + ay * dt
        if next_x >= distance:
            fraction = (distance - x) / (next_x - x)
            return (y + (next_y - y) * fraction,
                    vx + (next_vx - vx) * fraction, vy + (next_vy - vy) * fraction)
        if next_y < -2500 or next_y >= 30000 or next_vx <= 0:
            break
        x, y, vx, vy = next_x, next_y, next_vx, next_vy
    return None


@lru_cache(maxsize=2048)
def ap_trajectory_estimate(muzzle_speed, air_drag, caliber_mm, mass_kg, krupp, distance_km):
    """A level-target low-arc flight, followed by the community AP fit in mm."""
    caliber_m = caliber_mm / 1000
    drag = math.pi / 8 * air_drag * caliber_m**2 / mass_kg
    distance = distance_km * 1000
    low, high = 0., math.pi / 4
    upper = flight_sample(muzzle_speed, drag, distance, high)
    if upper is None or upper[0] < 0:
        return None
    for _ in range(14):
        pitch = (low + high) / 2
        sample = flight_sample(muzzle_speed, drag, distance, pitch)
        if sample is None or sample[0] < 0:
            low = pitch
        else:
            high, upper = pitch, sample
    _, vx, vy = upper
    impact_speed = math.hypot(vx, vy)
    penetration = 1e-7 * krupp * (mass_kg * impact_speed**2) ** .69 * caliber_m ** -1.07
    return round(penetration, 1), round(impact_speed, 1), round(math.degrees(math.atan2(-vy, vx)), 2)
