"""Tell an action's own label from a picture, a code name or its surrounding page."""

import re

from ..commands import element_dialog, element_role, quote
from ..decide.local import normalize

# A generic final action can commit a form without saying what it submits.
_FINISHES = re.compile(
    r"^(ok(ay)?|yes|confirm|continue|proceed|finish|done|complete|apply|accept|agree|go|"
    r"aceptar|sí|confirmar|continuar|valider|confirmer|continuer|oui|ja|bestätigen|weiter|fertig|sim|concluir|"
    r"ок|да|подтвердить|продолжить|готово|确定|确认|继续|確定|確認|続行|はい|확인|계속|예|موافق|نعم|تأكيد|متابعة|ठीक है|हाँ|जारी रखें|"
    r"sign[\s-]?up|register|enrol+|subscribe|donate|rsvp|join|(book|reserve|apply|join|register|subscribe|donate) now|"
    r"create (an |my |your )?account|confirm (my |your |the )?(order|booking|reservation)|"
    r"regístrate|registrarse|suscribirse|crear (una )?cuenta|reservar|s['’]inscrire|s['’]abonner|créer un compte|réserver|"
    r"registrieren|abonnieren|konto erstellen|jetzt buchen|inscrever-se|cadastrar(-se)?|criar conta|"
    r"зарегистрироваться|подписаться|注册|註冊|订阅|登録|登録する|가입|가입하기|구독|تسجيل|اشتراك|साइन अप करें)$",
    re.I,
)

# Names that say what an element is, not what it does.
_NO_NAME = re.compile(
    r"(link|icon|button|image|img|picture|photo|graphic|logo|group|cell|row|item|menu|menu item|more|more options|"
    r"options|untitled|unnamed|unlabell?ed|enlace|icono|botón|imagen|más|lien|icône|bouton|plus|symbol|schaltfläche|"
    r"bild|mehr|ícone|botão|imagem|mais)[\W\d_]*|[\W_]*",
    re.I,
)
# Words that name the picture or say it can be pressed, alone or together
# ("Unlabelled button", "Paper plane", "Press this button", "arrow.up.circle.fill").
_PICTURE_WORDS = frozenset(
    "link icon button btn image img picture photo graphic logo symbol glyph svg png unlabeled unlabelled unnamed untitled "
    "arrow arrows plane airplane aeroplane paperplane envelope chevron caret press click tap here".split()
)
# Only with one of the above: "Left" and "Circle" alone do say something.
_PICTURE_DETAILS = frozenset(
    "paper up upward upwards down downward right left forward circle square fill filled outline outlined solid bold "
    "small large the a an this that on to me it of in with and no without label name ic fa fas far bi mdi".split()
)
# A lone picture that apps use for sending. Next to it another name of the
# same control ("Show details") may be wrong, so it does not count.
_SEND_PICTURE = re.compile(r"[✈🛩🛫🕊🚀✉📧📨📩📤📮➤➢➣➔➜➝➞➠➡→⇒⇨↑⇧⬆⏎↵↩▶►⮕\ue000-\uf8ff\ufe0e\ufe0f\u200d\s]+")
# Pressing one changes a setting on the page, whatever its label.
_TOGGLES = {"checkbox", "check box", "radiobutton", "radio button", "radio", "switch", "slider", "incrementor"}


# A name written for code, never for a reader: "ember-1234", "react-aria:r3:",
# "composer_action", "actionButton", "9f8e7d6c5b", "1475". Not "10:30am", "MP3",
# "iCloud", a day or a year.
_CODE_NAME = re.compile(
    r"(?!(?:19|20)\d\d$)\d{4,}|(?=\S*[a-z])(?:[a-z][a-z-]*[-:_.#]+[a-z]*\d[\w:-]*|\w*[a-z0-9]_[a-z0-9]\w*|"
    r"[a-z]{2,}(?:[A-Z][a-z]+)+\d*|(?=[a-f-]*\d)[0-9a-f][0-9a-f-]{7,})"
)


def _names_a_picture(name: str) -> bool:
    words = {w for w in re.split(r"[\W\d_]+", name.lower()) if w}
    return bool(words & _PICTURE_WORDS) and words <= _PICTURE_WORDS | _PICTURE_DETAILS


def own_names(el: dict) -> list[str]:
    """What the element itself says to a reader: title, label, placeholder and
    help, and for plain text the text (a page can make any text a button).
    Never its id or an ancestor: in a browser that is often the page title."""
    keys = ("title", "label", "placeholder", "help")
    if element_role(el) in ("statictext", "text") and len(str(el.get("value") or "")) <= 60:
        keys += ("value",)  # longer text is a paragraph, not a button
    return [v.strip() for k in keys if isinstance(v := el.get(k), str) and v.strip()]


def _telling_names(el: dict) -> list[str]:
    """The element's own names that are words: no symbol, picture or code name."""
    own = [n for n in own_names(el) if len(n) > 80 or not _CODE_NAME.fullmatch(n)]
    return [n for n in (normalize(n).strip() for n in own) if not (_NO_NAME.fullmatch(n) or _names_a_picture(n))]


def unnamed(el: dict) -> bool:
    return element_role(el) not in _TOGGLES and not _telling_names(el)


def ambiguous(el: dict) -> bool:
    if any(_SEND_PICTURE.fullmatch(n) for n in own_names(el)):
        return True
    names = _telling_names(el)
    if not names:
        return element_role(el) not in _TOGGLES
    return any(_FINISHES.fullmatch(n) for n in names)


def focus_label(el: dict) -> str:
    role = element_role(el)
    names = own_names(el)
    label = f"{role} {quote(names[0][:80])}" if names and not unnamed(el) else f"unlabeled {role}"
    dialog = element_dialog(el)
    return label + (f" in dialog {quote(dialog[:80])}" if dialog else "")
