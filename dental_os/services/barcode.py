"""Code 128 barcodes (version 0.78), character set B (printable ASCII), drawn as an SVG with no outside libraries.
The pattern table is the standard one; tests check the encoder against known values."""

PATTERNS = (
    "11011001100", "11001101100", "11001100110", "10010011000", "10010001100", "10001001100",
    "10011001000", "10011000100", "10001100100", "11001001000", "11001000100", "11000100100",
    "10110011100", "10011011100", "10011001110", "10111001100", "10011101100", "10011100110",
    "11001110010", "11001011100", "11001001110", "11011100100", "11001110100", "11101101110",
    "11101001100", "11100101100", "11100100110", "11101100100", "11100110100", "11100110010",
    "11011011000", "11011000110", "11000110110", "10100011000", "10001011000", "10001000110",
    "10110001000", "10001101000", "10001100010", "11010001000", "11000101000", "11000100010",
    "10110111000", "10110001110", "10001101110", "10111011000", "10111000110", "10001110110",
    "11101110110", "11010001110", "11000101110", "11011101000", "11011100010", "11011101110",
    "11101011000", "11101000110", "11100010110", "11101101000", "11101100010", "11100011010",
    "11101111010", "11001000010", "11110001010", "10100110000", "10100001100", "10010110000",
    "10010000110", "10000101100", "10000100110", "10110010000", "10110000100", "10011010000",
    "10011000010", "10000110100", "10000110010", "11000010010", "11001010000", "11110111010",
    "11000010100", "10001111010", "10100111100", "10010111100", "10010011110", "10111100100",
    "10011110100", "10011110010", "11110100100", "11110010100", "11110010010", "11011011110",
    "11011110110", "11110110110", "10101111000", "10100011110", "10001011110", "10111101000",
    "10111100010", "11110101000", "11110100010", "10111011110", "10111101110", "11101011110",
    "11110101110", "11010000100", "11010010000", "11010011100",
)
STOP = "11000111010"
START_B = 104


class BarcodeError(ValueError):
    pass


def encode(text):
    """The bit string for text: 1 is a bar, 0 a space. Raises BarcodeError for anything outside printable ASCII or when empty."""
    text = text or ""
    if not text or len(text) > 40:
        raise BarcodeError("A barcode needs 1 to 40 characters.")
    values = []
    for ch in text:
        v = ord(ch) - 32
        if not 0 <= v <= 94:
            raise BarcodeError("Only printable ASCII characters can be in a barcode.")
        values.append(v)
    total = START_B + sum(v * (i + 1) for i, v in enumerate(values))
    codes = [START_B] + values + [total % 103]
    return "".join(PATTERNS[v] for v in codes) + STOP + "11"


def bars(text, module=2, height=60):
    """(width, height, rects) for drawing the barcode in a template: rects are (x, width) in pixels, with a 10-module quiet zone each side."""
    bits = encode(text)
    quiet = 10 * module
    rects, i = [], 0
    while i < len(bits):
        if bits[i] == "1":
            j = i
            while j < len(bits) and bits[j] == "1":
                j += 1
            rects.append((quiet + i * module, (j - i) * module))
            i = j
        else:
            i += 1
    return len(bits) * module + 2 * quiet, height, rects


def svg(text, module=2, height=60):
    """The same drawing as one SVG string. The text is not put into the SVG, so it needs no escaping."""
    width, height, rects = bars(text, module, height)
    body = "".join(f'<rect x="{x}" y="0" width="{w}" height="{height}"/>' for x, w in rects)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="barcode"><rect width="{width}" height="{height}" fill="#fff"/><g fill="#000">{body}</g></svg>')
