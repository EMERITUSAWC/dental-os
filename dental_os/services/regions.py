"""Country and currency facts. Nothing in the product is tied to one country: a clinic picks its own.

Each clinic stores its own country, currency and timezone. The table below only gives sensible
starting values when a clinic is created. All of it can be changed in Settings.

Phone rules are deliberately simple (calling code, trunk prefix, length of the national number).
Before launch in a market, replace them with a full phone-number library.
"""

# code: (name, calling code, trunk prefix, allowed national-number lengths, default timezone, currency)
COUNTRIES = {
    "GH": ("Ghana", "233", "0", (9,), "Africa/Accra", "GHS"),
    "NG": ("Nigeria", "234", "0", (10,), "Africa/Lagos", "NGN"),
    "KE": ("Kenya", "254", "0", (9,), "Africa/Nairobi", "KES"),
    "UG": ("Uganda", "256", "0", (9,), "Africa/Kampala", "UGX"),
    "TZ": ("Tanzania", "255", "0", (9,), "Africa/Dar_es_Salaam", "TZS"),
    "ZA": ("South Africa", "27", "0", (9,), "Africa/Johannesburg", "ZAR"),
    "SN": ("Senegal", "221", "", (9,), "Africa/Dakar", "XOF"),
    "CI": ("Côte d'Ivoire", "225", "", (10,), "Africa/Abidjan", "XOF"),
    "GB": ("United Kingdom", "44", "0", (9, 10), "Europe/London", "GBP"),
    "IE": ("Ireland", "353", "0", (8, 9), "Europe/Dublin", "EUR"),
    "DE": ("Germany", "49", "0", (10, 11), "Europe/Berlin", "EUR"),
    "FR": ("France", "33", "0", (9,), "Europe/Paris", "EUR"),
    "US": ("United States", "1", "", (10,), "America/New_York", "USD"),
    "CA": ("Canada", "1", "", (10,), "America/Toronto", "CAD"),
    # 0.89: more countries. Calling codes, trunk prefixes and national number lengths checked against Google's libphonenumber
    # metadata (version 9.0.45, fixed and mobile lengths). Timezones are the capital's IANA zone; a clinic can pick another.
    "ES": ("Spain", "34", "", (9,), "Europe/Madrid", "EUR"),
    "PT": ("Portugal", "351", "", (9,), "Europe/Lisbon", "EUR"),
    "NL": ("Netherlands", "31", "0", (9,), "Europe/Amsterdam", "EUR"),
    "BE": ("Belgium", "32", "0", (8, 9), "Europe/Brussels", "EUR"),
    "CH": ("Switzerland", "41", "0", (9,), "Europe/Zurich", "CHF"),
    "MX": ("Mexico", "52", "", (10,), "America/Mexico_City", "MXN"),
    "BR": ("Brazil", "55", "0", (10, 11), "America/Sao_Paulo", "BRL"),
    "AU": ("Australia", "61", "0", (9,), "Australia/Sydney", "AUD"),
    "NZ": ("New Zealand", "64", "0", (8, 9, 10), "Pacific/Auckland", "NZD"),
    "IN": ("India", "91", "0", (10,), "Asia/Kolkata", "INR"),
    "PK": ("Pakistan", "92", "0", (9, 10), "Asia/Karachi", "PKR"),
    "SG": ("Singapore", "65", "", (8,), "Asia/Singapore", "SGD"),
    "MY": ("Malaysia", "60", "0", (8, 9, 10), "Asia/Kuala_Lumpur", "MYR"),
    "PH": ("Philippines", "63", "0", (8, 9, 10), "Asia/Manila", "PHP"),
    "JP": ("Japan", "81", "0", (9, 10), "Asia/Tokyo", "JPY"),
    "AE": ("United Arab Emirates", "971", "0", (8, 9), "Asia/Dubai", "AED"),
    "SA": ("Saudi Arabia", "966", "0", (9,), "Asia/Riyadh", "SAR"),
    "QA": ("Qatar", "974", "", (8,), "Asia/Qatar", "QAR"),
    "EG": ("Egypt", "20", "0", (8, 9, 10), "Africa/Cairo", "EGP"),
    "MA": ("Morocco", "212", "0", (9,), "Africa/Casablanca", "MAD"),
    "RW": ("Rwanda", "250", "0", (8, 9), "Africa/Kigali", "RWF"),
    "ET": ("Ethiopia", "251", "0", (9,), "Africa/Addis_Ababa", "ETB"),
    "ZM": ("Zambia", "260", "0", (9,), "Africa/Lusaka", "ZMW"),
    "CM": ("Cameroon", "237", "", (9,), "Africa/Douala", "XAF"),
    "TG": ("Togo", "228", "", (8,), "Africa/Lome", "XOF"),
    "BF": ("Burkina Faso", "226", "", (8,), "Africa/Ouagadougou", "XOF"),
    "ML": ("Mali", "223", "", (8,), "Africa/Bamako", "XOF"),
    "GM": ("The Gambia", "220", "", (7,), "Africa/Banjul", "GMD"),
    "SL": ("Sierra Leone", "232", "0", (8,), "Africa/Freetown", "SLE"),
}

# code: (symbol put before the amount, digits after the decimal point)
CURRENCIES = {
    "GHS": ("GH₵ ", 2), "NGN": ("₦", 2), "KES": ("KSh ", 2), "UGX": ("USh ", 0), "TZS": ("TSh ", 2),
    "ZAR": ("R ", 2), "XOF": ("CFA ", 0), "GBP": ("£", 2), "EUR": ("€", 2), "USD": ("$", 2), "CAD": ("CA$", 2),
    # 0.89. Digits after the decimal point are ISO 4217 minor units, checked with the Babel library's currency data.
    "CHF": ("CHF ", 2), "MXN": ("MX$", 2), "BRL": ("R$", 2), "AUD": ("A$", 2), "NZD": ("NZ$", 2), "INR": ("₹", 2),
    "PKR": ("Rs ", 2), "SGD": ("S$", 2), "MYR": ("RM ", 2), "PHP": ("₱", 2), "JPY": ("¥", 0), "AED": ("AED ", 2),
    "SAR": ("SAR ", 2), "QAR": ("QAR ", 2), "EGP": ("E£", 2), "MAD": ("MAD ", 2), "RWF": ("RWF ", 0), "ETB": ("Br ", 2),
    "ZMW": ("K ", 2), "XAF": ("FCFA ", 0), "GMD": ("D ", 2), "SLE": ("Le ", 2),
}

# Ways of paying a clinic might switch on. Mobile money is common in Africa and rare elsewhere.
DEFAULT_METHODS = {
    "GH": "cash,mobile_money,card,bank_transfer,insurance",
    "NG": "cash,card,bank_transfer,insurance",
    "KE": "cash,mobile_money,card,bank_transfer,insurance",
    "UG": "cash,mobile_money,card,bank_transfer,insurance",
    "TZ": "cash,mobile_money,card,bank_transfer,insurance",
    "SN": "cash,mobile_money,card,bank_transfer,insurance",
    "CI": "cash,mobile_money,card,bank_transfer,insurance",
    "RW": "cash,mobile_money,card,bank_transfer,insurance",
    "ET": "cash,mobile_money,card,bank_transfer,insurance",
    "ZM": "cash,mobile_money,card,bank_transfer,insurance",
    "CM": "cash,mobile_money,card,bank_transfer,insurance",
    "TG": "cash,mobile_money,card,bank_transfer,insurance",
    "BF": "cash,mobile_money,card,bank_transfer,insurance",
    "ML": "cash,mobile_money,card,bank_transfer,insurance",
    "GM": "cash,mobile_money,card,bank_transfer,insurance",
    "SL": "cash,mobile_money,card,bank_transfer,insurance",
}
FALLBACK_METHODS = "cash,card,bank_transfer,insurance"


def country(code):
    return COUNTRIES.get((code or "").upper())


def defaults_for(code):
    """Starting settings for a new clinic in this country. Raises ValueError for an unknown code."""
    row = country(code)
    if not row:
        raise ValueError(f"Unknown country code {code!r}. Known: {', '.join(sorted(COUNTRIES))}.")
    name, _cc, _trunk, _lens, tz, cur = row
    code = code.upper()
    return {"country": code, "country_name": name, "timezone": tz, "currency": cur,
            "payment_methods": DEFAULT_METHODS.get(code, FALLBACK_METHODS)}


def currency_digits(code):
    return CURRENCIES[code][1] if code in CURRENCIES else 2
