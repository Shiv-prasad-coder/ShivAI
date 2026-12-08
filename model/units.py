"""Unit conversion: "5 km to miles", "100 f to c", "how many cm in an inch".

Works offline. Currencies are handled by model/live.py, so "10 pounds in
rupees" is left alone here (rupees isn't a unit), while "10 pounds in kg" is
converted.
"""

import re

# unit -> (kind, size in the kind's base unit). Base units: metre, kilogram,
# litre, second, metre/second, square metre, byte.
_UNITS = {
    "length": {
        1000: ["km", "kms", "kilometer", "kilometers", "kilometre", "kilometres"],
        1: ["m", "meter", "meters", "metre", "metres"],
        0.01: ["cm", "cms", "centimeter", "centimeters", "centimetre", "centimetres"],
        0.001: ["mm", "millimeter", "millimeters", "millimetre", "millimetres"],
        1609.344: ["mi", "mile", "miles"],
        0.9144: ["yd", "yard", "yards"],
        0.3048: ["ft", "foot", "feet"],
        0.0254: ["in", "inch", "inches"],
        1852: ["nautical mile", "nautical miles"],
    },
    "weight": {
        1000: ["tonne", "tonnes", "metric ton", "metric tons"],
        1: ["kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"],
        0.001: ["g", "gm", "gms", "gram", "grams"],
        0.000001: ["mg", "milligram", "milligrams"],
        0.45359237: ["lb", "lbs", "pound", "pounds"],
        0.028349523125: ["oz", "ounce", "ounces"],
        6.35029318: ["stone", "stones"],
    },
    "volume": {
        1: ["l", "liter", "liters", "litre", "litres", "ltr"],
        0.001: ["ml", "milliliter", "milliliters", "millilitre", "millilitres"],
        3.785411784: ["gallon", "gallons", "gal"],
        0.946352946: ["quart", "quarts"],
        0.473176473: ["pint", "pints"],
        0.2365882365: ["cup", "cups"],
        0.0295735295625: ["fl oz", "fluid ounce", "fluid ounces"],
        0.01478676478125: ["tablespoon", "tablespoons", "tbsp"],
        0.00492892159375: ["teaspoon", "teaspoons", "tsp"],
    },
    "time": {
        1: ["s", "sec", "secs", "second", "seconds"],
        60: ["min", "mins", "minute", "minutes"],
        3600: ["h", "hr", "hrs", "hour", "hours"],
        86400: ["day", "days"],
        604800: ["week", "weeks"],
        31557600: ["year", "years"],
    },
    "speed": {
        1: ["m/s", "mps", "meters per second", "metres per second"],
        1000 / 3600: ["km/h", "kmh", "kmph", "kph", "km per hour", "kilometers per hour",
                      "kilometres per hour"],
        1609.344 / 3600: ["mph", "miles per hour"],
        1852 / 3600: ["knot", "knots"],
    },
    "area": {
        1: ["sq m", "square meter", "square meters", "square metre", "square metres", "m2"],
        1000000: ["sq km", "square kilometer", "square kilometers", "square kilometre",
                  "square kilometres", "km2"],
        0.09290304: ["sq ft", "square foot", "square feet", "ft2"],
        4046.8564224: ["acre", "acres"],
        10000: ["hectare", "hectares", "ha"],
    },
    "data": {
        1: ["byte", "bytes"],
        1024: ["kb", "kilobyte", "kilobytes"],
        1024 ** 2: ["mb", "megabyte", "megabytes"],
        1024 ** 3: ["gb", "gigabyte", "gigabytes"],
        1024 ** 4: ["tb", "terabyte", "terabytes"],
    },
}

_TEMPERATURE = {
    "c": ["c", "°c", "celsius", "centigrade", "degree celsius", "degrees celsius"],
    "f": ["f", "°f", "fahrenheit", "degree fahrenheit", "degrees fahrenheit"],
    "k": ["kelvin"],
}

# Short names for the answer
_SYMBOL = {"c": "°C", "f": "°F", "k": "K"}

_LOOKUP = {}
for _kind, _sizes in _UNITS.items():
    for _size, _names in _sizes.items():
        for _name in _names:
            _LOOKUP[_name] = (_kind, _size, _names[0])
for _scale, _names in _TEMPERATURE.items():
    for _name in _names:
        _LOOKUP[_name] = ("temperature", _scale, _SYMBOL[_scale])

# Longest names first, so "square feet" wins over "feet"
_UNIT_PATTERN = "|".join(re.escape(name) for name in sorted(_LOOKUP, key=len, reverse=True))
_NUMBER = r"-?\d[\d,]*(?:\.\d+)?|-?\.\d+"

_CONVERT = re.compile(
    rf"^(?:convert\s+|what\s+is\s+|what's\s+|how\s+much\s+is\s+|how\s+many\s+\S+\s+(?:is|are|in)\s+)?"
    rf"(?P<amount>{_NUMBER})?\s*(?:a\s+|an\s+|one\s+)?(?:degrees?\s+)?(?P<source>{_UNIT_PATTERN})"
    rf"\s+(?:to|in|into|in\s+to|as|=)\s+(?:a\s+|an\s+)?(?:degrees?\s+)?(?P<target>{_UNIT_PATTERN})$")
# "how many cm in an inch", "how many grams in a kg"
_HOW_MANY = re.compile(
    rf"^how\s+many\s+(?P<target>{_UNIT_PATTERN})\s+(?:are\s+)?(?:in|make|makes)\s+"
    rf"(?:(?P<amount>{_NUMBER})\s*|a\s+|an\s+|one\s+)?(?P<source>{_UNIT_PATTERN})$")


def conversion_request(question):
    """(amount, source unit, target unit) if the question asks for a unit
    conversion, else None."""
    text = question.lower().strip().rstrip("?!. ")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(\d)\s*°\s*([cf])\b", r"\1 °\2", text)
    match = _HOW_MANY.match(text) or _CONVERT.match(text)
    if not match:
        return None
    source, target = match.group("source"), match.group("target")
    if _LOOKUP[source][0] != _LOOKUP[target][0] or _LOOKUP[source] == _LOOKUP[target]:
        return None
    amount_text = match.group("amount")
    # A bare "in"/"m"/"c" without a number is too ambiguous ("c to f" is fine)
    if amount_text is None and _LOOKUP[source][0] != "temperature" and len(source) == 1:
        return None
    amount = float(amount_text.replace(",", "")) if amount_text else 1.0
    return amount, source, target


def _to_celsius(value, scale):
    return {"c": value, "f": (value - 32) * 5 / 9, "k": value - 273.15}[scale]


def _from_celsius(value, scale):
    return {"c": value, "f": value * 9 / 5 + 32, "k": value + 273.15}[scale]


def _format(number):
    if number == 0:
        return "0"
    if abs(number) >= 1e15 or abs(number) < 1e-6:
        return f"{number:.4g}"
    if abs(number) >= 100:
        text = f"{number:,.2f}"
    elif abs(number) >= 1:
        text = f"{number:,.4f}"
    else:
        text = f"{number:.6f}"
    return text.rstrip("0").rstrip(".")


def convert(amount, source, target):
    kind, source_size, source_name = _LOOKUP[source]
    _, target_size, target_name = _LOOKUP[target]
    if kind == "temperature":
        result = _from_celsius(_to_celsius(amount, source_size), target_size)
    else:
        result = amount * source_size / target_size
    return result, source_name, target_name


# Names shown in answers (else the first name in the list above)
_DISPLAY = {"mi": "mile", "yd": "yard", "kb": "KB", "mb": "MB", "gb": "GB", "tb": "TB"}
# Words that get an "s" for amounts other than 1
_PLURAL = {"mile", "yard", "tonne", "cup", "gallon", "quart", "pint", "day", "week", "year",
           "knot", "acre", "hectare", "byte", "nautical mile"}


def _label(display, value):
    name = _DISPLAY.get(display, display)
    return name + "s" if name in _PLURAL and value != 1 else name


def unit_answer(question):
    """Answer a unit-conversion question, or None."""
    request = conversion_request(question)
    if not request:
        return None
    amount, source, target = request
    result, source_name, target_name = convert(amount, source, target)
    return (f"📏 **{_format(amount)} {_label(source_name, amount)} = "
            f"{_format(result)} {_label(target_name, float(_format(result).replace(',', '')))}**")
