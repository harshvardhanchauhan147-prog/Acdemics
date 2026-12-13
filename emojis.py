"""Premium (custom) emoji used in bot messages.

Each entry: name -> (custom emoji ID, fallback emoji).
Premium emoji render only in messages the bot sends directly, and only when the
bot owner has Telegram Premium. Otherwise the fallback emoji is shown.
"""

IDS = {
    # clean icons
    "badge":      ("5408940701431901997", "✅"),
    "check":      ("5409029658794537988", "✅"),
    "heartcheck": ("5444862970377040012", "🤍"),
    "link":       ("5409032416163540795", "🔗"),
    "link2":      ("5409257566939134596", "🔗"),
    "plane":      ("5408892365869952851", "📤"),
    "folder":     ("5409111052719767901", "📂"),
    "folder_open": ("5447408120752013199", "📁"),
    "star":       ("5408866162274480995", "⭐"),
    "bell":       ("5408908033910650707", "🔔"),
    "warn":       ("5408943604829794451", "⚠️"),
    "trash":      ("5408832111773757273", "🗑"),
    "cross":      ("5316660455744223443", "❌"),
    "thumb":      ("5447153029759397673", "👍"),
    "clock":      ("5445350406215465190", "🕒"),
    "pie":        ("5445146408153806223", "📊"),
    "ban":        ("5316538964004321334", "🚫"),
    # button icons
    "bolt":       ("5319070993254201336", "⚡"),
    "heart":      ("5316647102690900390", "❤️"),
    "star_o":     ("5444939047132755535", "⭐"),
    "pencil":     ("5445128296276718145", "✏️"),
    "chat":       ("5445140257760639304", "💬"),
    "tg":         ("5445163772706582819", "📢"),
    # cute touches (used sparingly)
    "bow":        ("5197426043278877540", "🎀"),
    "kitty_heart": ("5197439112864359127", "💖"),
}


def em(name):
    """Returns an HTML snippet for the premium emoji."""
    emoji_id, fallback = IDS[name]
    return f'<emoji id="{emoji_id}">{fallback}</emoji>'
