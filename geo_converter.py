import argparse
import math


class LocalGeoConverter:
    """Прямой и обратный перевод WGS84 (градусы) <-> локальные метры ENU (Восток, Север)."""

    A = 6378137.0               # Большая полуось эллипсоида WGS84, м
    F = 1.0 / 298.257223563     # Сжатие
    E2 = F * (2.0 - F)          # Квадрат первого эксцентриситета

    def __init__(self, lat0: float, lon0: float):
        self.lat0 = lat0
        self.lon0 = lon0

        lat0_rad = math.radians(lat0)
        sin_lat = math.sin(lat0_rad)
        denom = math.sqrt(1.0 - self.E2 * sin_lat * sin_lat)

        self._m_per_rad_lat = self.A * (1.0 - self.E2) / (denom ** 3)
        self._m_per_rad_lon = (self.A / denom) * math.cos(lat0_rad)

    def to_meters(self, lat: float, lon: float) -> tuple[float, float]:
        """(lat, lon) -> (x_east, y_north) в метрах относительно (lat0, lon0)."""
        x_east = math.radians(lon - self.lon0) * self._m_per_rad_lon
        y_north = math.radians(lat - self.lat0) * self._m_per_rad_lat
        return x_east, y_north

    def to_latlon(self, x_east: float, y_north: float) -> tuple[float, float]:
        """(x_east, y_north) в метрах -> (lat, lon) в градусах."""
        lat = self.lat0 + math.degrees(y_north / self._m_per_rad_lat)
        lon = self.lon0 + math.degrees(x_east / self._m_per_rad_lon)
        return lat, lon


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Перевод WGS84 (градусы) <-> локальные метры ENU")
    parser.add_argument("lat0", type=float, help="Широта опорной точки (0,0) в градусах")
    parser.add_argument("lon0", type=float, help="Долгота опорной точки (0,0) в градусах")
    parser.add_argument("val1", type=float, help="Широта цели (или X восток в метрах с флагом -r)")
    parser.add_argument("val2", type=float, help="Долгота цели (или Y север в метрах с флагом -r)")
    parser.add_argument("-r", "--reverse", action="store_true", help="Обратный перевод: метры (X, Y) -> градусы (lat, lon)")

    args = parser.parse_args()
    conv = LocalGeoConverter(args.lat0, args.lon0)

    if args.reverse:
        lat, lon = conv.to_latlon(args.val1, args.val2)
        print(f"Вход (м):     X = {args.val1:+.4f} м, Y = {args.val2:+.4f} м")
        print(f"Результат:    lat = {lat:.8f}, lon = {lon:.8f}")
    else:
        x, y = conv.to_meters(args.val1, args.val2)
        dist = math.hypot(x, y)
        print(f"Вход (deg):   lat = {args.val1:.8f}, lon = {args.val2:.8f}")
        print(f"Результат:    X (Восток) = {x:+.4f} м, Y (Север) = {y:+.4f} м | Расстояние = {dist:.4f} м")