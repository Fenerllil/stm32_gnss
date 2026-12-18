import csv
import sys
import math
import matplotlib
if not os.environ.get("MPLBACKEND") and sys.platform == "darwin":
    matplotlib.use("MacOSX")

import pynmea2
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from geo_converter import LocalGeoConverter


def load_data(log_file):
    """Возвращает (records, stm32_xy):
    records = [(lat, lon, qual), ...]
    stm32_xy = [(x_m, y_m), ...] для CSV от STM32 или None для сырого NMEA.
    """
    records = []

    if log_file.lower().endswith('.csv'):
        stm32_xy = []
        with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    lat = float(row['lat'])
                    lon = float(row['lon'])
                    qual = int(row['fix'])
                    xm = float(row['x_m'])
                    ym = float(row['y_m'])
                    if lat != 0.0 and lon != 0.0:
                        records.append((lat, lon, qual))
                        stm32_xy.append((xm, ym))
                except (KeyError, ValueError, TypeError):
                    continue
        return records, stm32_xy

    # Обычный NMEA-лог
    with open(log_file, 'r', errors='ignore') as f:
        for line in f:
            idx = line.find('$')
            if idx == -1:
                continue
            nmea = line[idx:].strip()
            if nmea.startswith(('$GNGGA', '$GPGGA')):
                try:
                    msg = pynmea2.parse(nmea)
                    lat = getattr(msg, 'latitude', 0.0)
                    lon = getattr(msg, 'longitude', 0.0)
                    qual = int(getattr(msg, 'gps_qual', 0) or 0)
                    if lat != 0.0 and lon != 0.0:
                        records.append((lat, lon, qual))
                except (pynmea2.ParseError, ValueError, TypeError):
                    continue
    return records, None


def analyze_and_plot(log_file, static_range=None, ref_radius=None, only_fix_sko=True):
    print(f"\nЧитаем файл: {log_file}...")
    try:
        records, stm32_xy = load_data(log_file)
    except FileNotFoundError:
        print(f"Ошибка: Файл {log_file} не найден!")
        return

    if not records:
        print("В файле не найдено валидных данных с координатами.")
        return

    quals = [q for _, _, q in records]
    total_points = len(records)

    static_start = 0
    static_end = total_points
    if static_range:
        static_start = max(0, static_range[0])
        static_end = min(total_points, static_range[1])
        if static_start >= static_end:
            print("Ошибка: начальный индекс статики должен быть меньше конечного.")
            return

    # Опорная точка (0,0): первая точка FIX в выбранном окне (или начало окна)
    origin_idx = static_start
    if only_fix_sko:
        for i in range(static_start, static_end):
            if quals[i] == 4:
                origin_idx = i
                break

    origin_lat, origin_lon, _ = records[origin_idx]
    converter = LocalGeoConverter(origin_lat, origin_lon)
    py_pts = [converter.to_meters(lat, lon) for lat, lon, _ in records]

    if stm32_xy is not None:
        # Используем метры, посчитанные самой STM32 (просто переносим ноль в origin_idx)
        ox, oy = stm32_xy[origin_idx]
        x = [p[0] - ox for p in stm32_xy]
        y = [p[1] - oy for p in stm32_xy]

        # Сверка точности STM32 с вашим Python-конвертером
        diffs = [math.hypot(sx - px, sy - py) for (sx, sy), (px, py) in zip(zip(x, y), py_pts)]
        print(f"Сверка STM32 vs Python LocalGeoConverter -> макс. расхождение: {max(diffs) * 1000:.2f} мм")
        source_tag = "STM32 ENU"
    else:
        x = [p[0] for p in py_pts]
        y = [p[1] for p in py_pts]
        source_tag = "NMEA лог (Python)"

    # Выборка для расчёта СКО
    window_indices = range(static_start, static_end)
    if only_fix_sko and any(quals[i] == 4 for i in window_indices):
        stat_indices = [i for i in window_indices if quals[i] == 4]
        mode_label = "только RTK FIX [4]"
    else:
        stat_indices = list(window_indices)
        mode_label = "все статусы в окне"

    sx = [x[i] for i in stat_indices]
    sy = [y[i] for i in stat_indices]
    pts_count = len(sx)

    mean_x = sum(sx) / pts_count
    mean_y = sum(sy) / pts_count
    var_x = sum((xi - mean_x) ** 2 for xi in sx) / pts_count
    var_y = sum((yi - mean_y) ** 2 for yi in sy) / pts_count

    sko_x, sko_y = math.sqrt(var_x), math.sqrt(var_y)
    sko_2d = math.sqrt(var_x + var_y)

    fix_cnt = sum(1 for q in quals if q == 4)
    float_cnt = sum(1 for q in quals if q == 5)
    other_cnt = total_points - fix_cnt - float_cnt

    print(f"Всего эпох GGA: {total_points} (FIX=4: {fix_cnt}, FLOAT=5: {float_cnt}, прочие: {other_cnt})")
    print(f"Расчёт СКО [{static_start}:{static_end}] ({mode_label}, {pts_count} шт) -> СКО 2D: {sko_2d:.4f} м")

    work_x, work_y = x[static_start:], y[static_start:]
    max_dist = max(math.hypot(xi, yi) for xi, yi in zip(work_x, work_y))
    if max_dist <= 0.3:
        major_step, minor_step = 0.05, 0.01
    elif max_dist <= 1.5:
        major_step, minor_step = 0.2, 0.05
    elif max_dist <= 5.0:
        major_step, minor_step = 1.0, 0.1
    else:
        major_step, minor_step = 1.0, 0.5

    fig, ax = plt.subplots(figsize=(10, 10))

    ax.plot(work_x, work_y, '-', color='#4A6FE3', linewidth=1, alpha=0.45, label='Траектория (рабочий участок)')

    work_quals = quals[static_start:]
    fix_x = [xi for xi, q in zip(work_x, work_quals) if q == 4]
    fix_y = [yi for yi, q in zip(work_y, work_quals) if q == 4]
    flt_x = [xi for xi, q in zip(work_x, work_quals) if q == 5]
    flt_y = [yi for yi, q in zip(work_y, work_quals) if q == 5]
    oth_x = [xi for xi, q in zip(work_x, work_quals) if q not in (4, 5)]
    oth_y = [yi for yi, q in zip(work_y, work_quals) if q not in (4, 5)]

    if fix_x:
        ax.scatter(fix_x, fix_y, c='#00AA00', s=24, zorder=3, label=f'RTK FIX [4] ({len(fix_x)})')
    if flt_x:
        ax.scatter(flt_x, flt_y, c='#FF8C00', s=24, zorder=3, label=f'RTK FLOAT [5] ({len(flt_x)})')
    if oth_x:
        ax.scatter(oth_x, oth_y, c='#D00000', s=24, zorder=3, label=f'SINGLE/DGPS ({len(oth_x)})')

    if ref_radius and ref_radius > 0:
        circle_ref = patches.Circle((0, 0), ref_radius, fill=False, color='red', linestyle='--', linewidth=1.8,
                                    label=f'Эталонный радиус {ref_radius} м')
        ax.add_patch(circle_ref)

    circle_sko = patches.Circle((mean_x, mean_y), sko_2d, fill=False, color='#007700', linestyle='-', linewidth=2.2,
                                label=f'СКО статики ({sko_2d:.3f} м)')
    ax.add_patch(circle_sko)

    ax.plot(0, 0, 'kx', markersize=10, markeredgewidth=2, zorder=4, label=f'Начало отсчёта (эпоха {origin_idx})')

    ax.set_title(f'Анализ GNSS-траектории [{source_tag}] (Макс. удаление: {max_dist:.2f} м)')
    ax.set_xlabel('Смещение на Восток (X), м')
    ax.set_ylabel('Смещение на Север (Y), м')

    ax.xaxis.set_major_locator(plt.MultipleLocator(major_step))
    ax.yaxis.set_major_locator(plt.MultipleLocator(major_step))
    ax.xaxis.set_minor_locator(plt.MultipleLocator(minor_step))
    ax.yaxis.set_minor_locator(plt.MultipleLocator(minor_step))

    ax.grid(which='major', color='#666666', linestyle='-', alpha=0.5)
    ax.grid(which='minor', color='#CCCCCC', linestyle=':', alpha=0.5)

    textstr = (
        f"Источник: {source_tag}\n"
        f"Статика [{static_start}:{static_end}] ({pts_count} шт, {mode_label}):\n"
        f"СКО X: {sko_x:.4f} м\n"
        f"СКО Y: {sko_y:.4f} м\n"
        f"СКО 2D: {sko_2d:.4f} м"
    )
    props = dict(boxstyle='round', facecolor='white', alpha=0.92, edgecolor='gray')
    ax.text(0.02, 0.98, textstr, transform=ax.transAxes, fontsize=10.5, verticalalignment='top', bbox=props)

    ax.legend(loc='lower right')
    ax.axis('equal')
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    print("Укажите путь к NMEA-логу или _stm32.csv (перетащите файл в терминал):")
    log_path = input("> ").strip('\'" ').replace("\\ ", " ")

    if not log_path:
        print("Путь не указан, завершаем работу.")
        sys.exit(0)

    print("\nУкажите диапазон эпох GGA для расчёта СКО статики (например: 60 или 45-211, Enter = весь лог):")
    static_input = input("> ").strip()

    static_range = None
    if static_input:
        if '-' in static_input:
            parts = static_input.split('-')
            try:
                static_range = (int(parts[0]), int(parts[1]))
            except ValueError:
                pass
        else:
            try:
                static_range = (0, int(static_input))
            except ValueError:
                pass

    print("\nИсключать точки без RTK FIX [4] из расчёта СКО? (Enter = да, n = считать по всем точкам):")
    fix_input = input("> ").strip().lower()
    only_fix = (fix_input != 'n')

    print("\nРадиус эталонного круга в метрах (например: 1, 0.2, Enter = без круга):")
    rad_input = input("> ").strip()
    try:
        ref_rad = float(rad_input.replace(',', '.')) if rad_input else None
    except ValueError:
        ref_rad = None

    analyze_and_plot(log_path, static_range=static_range, ref_radius=ref_rad, only_fix_sko=only_fix)
"""source ~/venv/bin/activate
python nmea_parser.py"""