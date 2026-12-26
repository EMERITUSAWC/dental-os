"""French wording. The key is the English wording used in the templates and in the code (see i18n.py). Keep the %(names)s and
{fields} exactly as they are in the English. A test checks this file against the templates."""
import re

_FR = {
    # ---- menus
    "Main menu": "Menu principal",
    "Today": "Aujourd'hui",
    "Diary": "Agenda",
    "Patients": "Patients",
    "Recalls": "Rappels",
    "Messages": "Messages",
    "Lab": "Labo",
    "Stock": "Stock",
    "Claims": "Remboursements",
    "Plans": "Plans de soins",
    "Memberships": "Adhésions",
    "Reports": "Rapports",
    "All clinics": "Tous les cabinets",
    "Staff": "Équipe",
    "Tools": "Outils",
    "Settings": "Paramètres",
    "Activity": "Activité",
    "Log out": "Se déconnecter",

    # ---- sign in
    "Log in": "Se connecter",
    "Username": "Nom d'utilisateur",
    "Password": "Mot de passe",
    "Your code": "Votre code",
    "Open your authenticator app and type the 6-digit code it shows. If you have lost your phone, type one of your recovery codes instead.":
        "Ouvrez votre application d'authentification et saisissez le code à 6 chiffres qu'elle affiche. Si vous avez perdu votre téléphone, saisissez plutôt l'un de vos codes de secours.",
    "Code": "Code",
    "Continue": "Continuer",
    "Start again": "Recommencer",

    # ---- documents: common
    "Patient": "Patient",
    "Date": "Date",
    "Amount": "Montant",
    "Total": "Total",
    "Balance": "Solde",
    "Note": "Note",
    "Voided:": "Annulé :",
    "tooth": "dent",
    "days": "jours",

    # ---- receipt
    "Receipt": "Reçu",
    "VOIDED": "ANNULÉ",
    "Received from": "Reçu de",
    "Paid by": "Payé par",
    "ref": "réf.",
    "Credit on account": "Crédit sur le compte",
    "Balance now": "Solde actuel",
    "Received by": "Reçu par",
    "Thank you. This is a payment receipt.": "Merci. Ceci est un reçu de paiement.",

    # ---- invoice
    "Invoice": "Facture",
    "Tax": "Taxe",
    "number": "numéro",
    "VOID": "ANNULÉE",
    "Billed to": "Facturé à",
    "Issued": "Émise le",
    "Pay by": "À payer avant le",
    "Description": "Description",
    "Subtotal": "Sous-total",
    "on": "sur",
    "(included in the prices)": "(inclus dans les prix)",
    "Payments, discounts and insurance are shown on the patient's statement.":
        "Les paiements, les remises et l'assurance figurent sur le relevé de compte du patient.",

    # ---- statement
    "Statement": "Relevé de compte",
    "What": "Détail",
    "voided": "annulé",
    "Credit:": "Crédit :",
    "Nothing to pay:": "Rien à payer :",
    "Of the amount due:": "Sur le montant dû :",
    "the insurer is expected to pay": "l'assureur doit payer",
    "Payment": "Paiement",
    "Membership fee": "Cotisation d'adhésion",
    "Cash": "Espèces",
    "Mobile money": "Mobile money",
    "Card": "Carte",
    "Bank transfer": "Virement bancaire",
    "Insurance": "Assurance",
    "Birthday offer": "Offre d'anniversaire",
    "Seasonal offer": "Offre de saison",
    "Other discount": "Autre remise",
    "Write-off": "Abandon de créance",
    "Correction": "Correction",

    # ---- quote
    "Quote": "Devis",
    "Treatment quote": "Devis de soins",
    "Plan": "Plan",
    "Phase %(n)s": "Phase %(n)s",
    "Phase %(n)s total": "Total de la phase %(n)s",
    "Total:": "Total :",
    "Deposit paid:": "Acompte versé :",
    "This is an estimate, not a fixed price. The cost may change if the dentist finds that more treatment is needed once work begins. You will be told before any change. You can say no to any part of this plan.":
        "Ceci est une estimation, pas un prix ferme. Le coût peut changer si le dentiste constate que des soins supplémentaires sont nécessaires une fois le travail commencé. Vous serez prévenu avant tout changement. Vous pouvez refuser n'importe quelle partie de ce plan.",

    # ---- consent
    "Signed by": "Signé par",
    "the patient": "le patient",
    "parent": "parent",
    "legal guardian": "tuteur légal",
    "authorised person": "personne autorisée",
    "How": "Mode",
    "Typed on screen": "Saisi à l'écran",
    "On paper": "Sur papier",
    "When": "Date et heure",
    "at": "à",
    "Recorded by": "Enregistré par",
    "Withdrawn": "Retiré",

    # ---- patient's private page
    "Hello %(name)s. This page is only for you. Please do not share its address.":
        "Bonjour %(name)s. Cette page est réservée à vous seul. Merci de ne pas partager son adresse.",
    "Your visits": "Vos rendez-vous",
    "with": "avec",
    "You confirmed": "Vous avez confirmé",
    "You said you cannot come": "Vous avez dit que vous ne pouvez pas venir",
    "I will be there": "Je serai là",
    "I cannot come": "Je ne peux pas venir",
    "You have no visits booked.": "Vous n'avez aucun rendez-vous.",
    "Your quote: %(title)s": "Votre devis : %(title)s",
    "Type your full name to accept": "Saisissez votre nom complet pour accepter",
    "I am": "Je suis",
    "the patient's parent": "le parent du patient",
    "the patient's guardian": "le tuteur légal du patient",
    "I have read the costs above and I agree to this treatment plan": "J'ai lu les coûts ci-dessus et j'accepte ce plan de soins",
    "Accepting does not book anything. The clinic will contact you to arrange the visits.":
        "Accepter ne réserve rien. Le cabinet vous contactera pour organiser les rendez-vous.",
    "Accept this quote": "Accepter ce devis",
    "Your account": "Votre compte",
    "Amount due:": "Montant dû :",
    "Please ask the clinic how to pay.": "Veuillez demander au cabinet comment payer.",
    "You have a credit of %(amount)s.": "Vous avez un crédit de %(amount)s.",
    "Nothing is due.": "Vous ne devez rien.",
    "Your health form": "Votre questionnaire de santé",
    "Thank you. The clinic is checking the form you sent.": "Merci. Le cabinet vérifie le questionnaire que vous avez envoyé.",
    "Please tell us about your health before your visit. It takes about two minutes.":
        "Merci de nous renseigner sur votre santé avant votre rendez-vous. Cela prend environ deux minutes.",
    "Update my health form": "Mettre à jour mon questionnaire de santé",
    "Fill in my health form": "Remplir mon questionnaire de santé",
    "Our team": "Notre équipe",
    "our team": "notre équipe",

    # ---- health form
    "Health form": "Questionnaire de santé",
    "Please answer as well as you can. A member of the clinical team will read it. If something is urgent, call the clinic.":
        "Répondez du mieux que vous pouvez. Un membre de l'équipe soignante le lira. En cas d'urgence, appelez le cabinet.",
    "Health conditions (for example diabetes, asthma, heart problems). Write none if there are none.":
        "Problèmes de santé (par exemple diabète, asthme, problèmes cardiaques). Écrivez « aucun » s'il n'y en a pas.",
    "Medicines you take": "Médicaments que vous prenez",
    "Allergies (medicines, latex, anything else)": "Allergies (médicaments, latex, autre)",
    "I take blood thinners (for example warfarin or aspirin every day)":
        "Je prends des anticoagulants (par exemple de la warfarine, ou de l'aspirine tous les jours)",
    "Are you pregnant?": "Êtes-vous enceinte ?",
    "Not applicable": "Sans objet",
    "No": "Non",
    "Yes": "Oui",
    "Do you smoke?": "Fumez-vous ?",
    "Prefer not to say": "Je préfère ne pas répondre",
    "Never": "Jamais",
    "I used to": "Avant, oui",
    "Anything else we should know?": "Autre chose que nous devrions savoir ?",
    "It is fine to send me appointment messages on WhatsApp": "Vous pouvez m'envoyer des messages sur mes rendez-vous par WhatsApp",
    "Send to the clinic": "Envoyer au cabinet",
    "Back": "Retour",

    # ---- online booking
    "Ask for a visit": "Demander un rendez-vous",
    "Choose a time that suits you. This is a request. The clinic will confirm it by phone or WhatsApp.":
        "Choisissez un horaire qui vous convient. Il s'agit d'une demande. Le cabinet la confirmera par téléphone ou par WhatsApp.",
    "Dentist": "Dentiste",
    "First available": "Premier créneau disponible",
    "Show times": "Voir les horaires",
    "Leave this empty": "Laissez ce champ vide",
    "Pick a time": "Choisissez un horaire",
    "There are no free times in the next %(days)s days. Please contact the clinic directly.":
        "Il n'y a aucun horaire libre dans les %(days)s prochains jours. Merci de contacter directement le cabinet.",
    "About you": "À propos de vous",
    "First name": "Prénom",
    "Last name": "Nom",
    "Phone (WhatsApp if you can)": "Téléphone (WhatsApp si possible)",
    "Email (optional)": "E-mail (facultatif)",
    "What is the visit for?": "Quel est le motif du rendez-vous ?",
    "Anything we should know? (optional, please do not write medical details here)":
        "Autre chose à nous dire ? (facultatif, merci de ne pas écrire de détails médicaux ici)",
    "Ask for this time": "Demander cet horaire",
    "We keep your details only to arrange your visit.": "Nous gardons vos coordonnées uniquement pour organiser votre rendez-vous.",
    "Request received": "Demande reçue",
    "Thank you": "Merci",
    "We have your request. It is not a confirmed booking yet. The clinic will contact you to confirm, or to suggest another time.":
        "Nous avons bien reçu votre demande. Ce n'est pas encore un rendez-vous confirmé. Le cabinet vous contactera pour confirmer, ou pour proposer un autre horaire.",
    "Consultation": "Consultation",
    "Cleaning & preventive care": "Détartrage et soins préventifs",
    "Fillings & restorations": "Plombages et restaurations",
    "Root canal treatment": "Traitement de canal",
    "Tooth extractions": "Extractions dentaires",
    "Crowns": "Couronnes",
    "Bridges": "Bridges",
    "Dentures": "Prothèses dentaires",
    "Implants": "Implants",
    "Orthodontics & smile enhancement": "Orthodontie et esthétique du sourire",
    "Dental imaging": "Imagerie dentaire",
    "Emergency or pain": "Urgence ou douleur",
    "Not sure yet": "Je ne sais pas encore",

    # ---- what the visitor sees after pressing a button, or when something is wrong
    "Thank you. We have your answer.": "Merci. Nous avons bien reçu votre réponse.",
    "Thank you. The clinic has your agreement and will contact you to book.":
        "Merci. Le cabinet a bien reçu votre accord et vous contactera pour fixer les rendez-vous.",
    "Thank you. The clinic will check your answers.": "Merci. Le cabinet vérifiera vos réponses.",
    "Too many requests from this connection. Please try again later, or contact the clinic directly.":
        "Trop de demandes depuis cette connexion. Merci de réessayer plus tard, ou de contacter directement le cabinet.",
    "We are getting a lot of requests right now. Please try again later, or contact the clinic directly.":
        "Nous recevons beaucoup de demandes en ce moment. Merci de réessayer plus tard, ou de contacter directement le cabinet.",
    "We cannot take more requests online right now. Please contact the clinic directly.":
        "Nous ne pouvons pas prendre d'autres demandes en ligne pour le moment. Merci de contacter directement le cabinet.",
    "First name is needed.": "Le prénom est obligatoire.",
    "Last name is needed.": "Le nom est obligatoire.",
    "That email address does not look right.": "Cette adresse e-mail ne semble pas correcte.",
    "Enter a phone number.": "Saisissez un numéro de téléphone.",
    "Phone numbers can only have digits, spaces and a leading +.": "Un numéro de téléphone ne peut contenir que des chiffres, des espaces et un + au début.",
    "That phone number looks the wrong length.": "Ce numéro de téléphone n'a pas la bonne longueur.",
    "Phone numbers can only have digits and spaces.": "Un numéro de téléphone ne peut contenir que des chiffres et des espaces.",
    "Start the number with the country code, for example +233 or +44.": "Commencez le numéro par l'indicatif du pays, par exemple +233 ou +44.",
    "Pick what the visit is for.": "Choisissez le motif du rendez-vous.",
    "Pick one of the times shown.": "Choisissez l'un des horaires proposés.",
    "Pick a dentist from the list.": "Choisissez un dentiste dans la liste.",
    "Sorry, that time has just been taken or is no longer offered. Please pick another.":
        "Désolé, cet horaire vient d'être pris ou n'est plus proposé. Merci d'en choisir un autre.",
    "We already have a request from this number for that time.": "Nous avons déjà une demande de ce numéro pour cet horaire.",
    "Pick one of the two answers.": "Choisissez l'une des deux réponses.",
    "That visit was not found.": "Ce rendez-vous est introuvable.",
    "That quote was not found, or it is not waiting for an answer.": "Ce devis est introuvable, ou il n'attend pas de réponse.",
    "Enter the full name of the person who agreed.": "Saisissez le nom complet de la personne qui a donné son accord.",
    "Tick the box to confirm the patient has seen the cost and agreed.": "Cochez la case pour confirmer que le patient a vu le coût et qu'il est d'accord.",
    "This patient is under 18. A parent or guardian needs to agree.": "Ce patient a moins de 18 ans. Un parent ou un tuteur doit donner son accord.",
    "Only booked appointments can be confirmed.": "Seuls les rendez-vous fixés peuvent être confirmés.",
    "Your last form is still waiting to be checked by the clinic. Thank you.": "Votre dernier questionnaire attend encore d'être vérifié par le cabinet. Merci.",
    "One of your answers is too long. Please shorten it.": "L'une de vos réponses est trop longue. Merci de la raccourcir.",
    "Please answer at least one question. If nothing applies, write 'none' under conditions.":
        "Merci de répondre à au moins une question. Si rien ne s'applique, écrivez « aucun » sous les problèmes de santé.",
}

# The wording of each kind of message when the patient's language is French and the clinic has kept the starter wording.
STARTERS_FR = {
    "confirmation": "Bonjour {first_name}, ici {clinic}. Nous avons fixé votre rendez-vous avec {dentist} le {day} à {time}. "
                    "Merci de répondre OUI pour confirmer, ou de nous dire si vous avez besoin d'un autre horaire.",
    "reminder": "Bonjour {first_name}, un rappel de {clinic} : votre rendez-vous avec {dentist} est prévu le {day} à {time}. "
                "Merci de répondre OUI pour confirmer.",
    "recall": "Bonjour {first_name}, ici {clinic}. C'est bientôt le moment de votre prochain contrôle. "
              "Répondez à ce message et nous trouverons un horaire qui vous convient.",
    "plan_followup": "Bonjour {first_name}, ici {clinic}. Nous faisons suite aux soins dont nous avons parlé. "
                     "Si vous avez des questions, ou si vous souhaitez prendre rendez-vous, répondez simplement à ce message.",
    "review_request": "Bonjour {first_name}, merci de votre visite chez {clinic}. Si vous avez été satisfait de votre visite, "
                      "pourriez-vous nous laisser un court avis ? {review_link}",
    "birthday": "Joyeux anniversaire {first_name}, de la part de toute l'équipe de {clinic}.",
    "reactivation": "Bonjour {first_name}, ici {clinic}. Cela fait un moment que nous ne vous avons pas vu. "
                    "Si vous souhaitez un contrôle, répondez à ce message et nous trouverons un horaire qui vous convient.",
    "immunisation_due": "Bonjour, ici {clinic}. Une vaccination est prévue pour {first_name}. "
                        "Répondez à ce message et nous trouverons un horaire qui vous convient.",
    "register_review": "Bonjour {first_name}, ici {clinic}. C'est le moment de votre bilan de santé régulier. "
                       "Répondez à ce message et nous trouverons un horaire qui vous convient.",
    "portal_link": "Bonjour {first_name}, voici votre lien privé vers {clinic} : {link} Il affiche vos rendez-vous et vous permet "
                   "de remplir votre questionnaire de santé. Merci de ne pas le partager.",
}


def _typography(text):
    """French puts a non-breaking space before ? ! : and ; and inside « ». Written plainly above, fixed here."""
    text = re.sub(r" ([?!:;])", " \\1", text)
    return text.replace("« ", "« ").replace(" »", " »")


from .i18n_fr_staff import STAFF as _STAFF  # noqa: E402
_clash = sorted(k for k in _STAFF if k in _FR and _FR[k] != _STAFF[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF)
from .i18n_fr_staff2 import STAFF2 as _STAFF2  # noqa: E402
_clash = sorted(k for k in _STAFF2 if k in _FR and _FR[k] != _STAFF2[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF2)
from .i18n_fr_staff3 import STAFF3 as _STAFF3  # noqa: E402
_clash = sorted(k for k in _STAFF3 if k in _FR and _FR[k] != _STAFF3[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF3)
from .i18n_fr_staff4 import STAFF4 as _STAFF4  # noqa: E402
_clash = sorted(k for k in _STAFF4 if k in _FR and _FR[k] != _STAFF4[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF4)
from .i18n_fr_staff5 import STAFF5 as _STAFF5  # noqa: E402
_clash = sorted(k for k in _STAFF5 if k in _FR and _FR[k] != _STAFF5[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF5)
from .i18n_fr_staff6 import STAFF6 as _STAFF6  # noqa: E402
_clash = sorted(k for k in _STAFF6 if k in _FR and _FR[k] != _STAFF6[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF6)
from .i18n_fr_staff7 import MESSAGES as _STAFF7  # noqa: E402
_clash = sorted(k for k in _STAFF7 if k in _FR and _FR[k] != _STAFF7[k])
if _clash:
    raise RuntimeError("French wording given twice with different text: %s" % _clash)
_FR.update(_STAFF7)
from .i18n_fr_staff8 import STAFF8 as _STAFF8, MESSAGES8 as _MESSAGES8  # noqa: E402
for _part in (_STAFF8, _MESSAGES8):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff9 import STAFF9 as _STAFF9, MESSAGES9 as _MESSAGES9  # noqa: E402
for _part in (_STAFF9, _MESSAGES9):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff10 import STAFF10 as _STAFF10, MESSAGES10 as _MESSAGES10  # noqa: E402
for _part in (_STAFF10, _MESSAGES10):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff11 import STAFF11 as _STAFF11, MESSAGES11 as _MESSAGES11  # noqa: E402
for _part in (_STAFF11, _MESSAGES11):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff12 import STAFF12 as _STAFF12, MESSAGES12 as _MESSAGES12  # noqa: E402
for _part in (_STAFF12, _MESSAGES12):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff13 import STAFF13 as _STAFF13, MESSAGES13 as _MESSAGES13  # noqa: E402
for _part in (_STAFF13, _MESSAGES13):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff14 import STAFF14 as _STAFF14, MESSAGES14 as _MESSAGES14  # noqa: E402
for _part in (_STAFF14, _MESSAGES14):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff15 import STAFF15 as _STAFF15, MESSAGES15 as _MESSAGES15  # noqa: E402
for _part in (_STAFF15, _MESSAGES15):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff16 import STAFF16 as _STAFF16, MESSAGES16 as _MESSAGES16  # noqa: E402
for _part in (_STAFF16, _MESSAGES16):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff17 import STAFF17 as _STAFF17, MESSAGES17 as _MESSAGES17  # noqa: E402
for _part in (_STAFF17, _MESSAGES17):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff18 import STAFF18 as _STAFF18, MESSAGES18 as _MESSAGES18  # noqa: E402
for _part in (_STAFF18, _MESSAGES18):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff19 import STAFF19 as _STAFF19, MESSAGES19 as _MESSAGES19  # noqa: E402
for _part in (_STAFF19, _MESSAGES19):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff20 import STAFF20 as _STAFF20, MESSAGES20 as _MESSAGES20  # noqa: E402
for _part in (_STAFF20, _MESSAGES20):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff21 import STAFF21 as _STAFF21, MESSAGES21 as _MESSAGES21  # noqa: E402
for _part in (_STAFF21, _MESSAGES21):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff22 import STAFF22 as _STAFF22, MESSAGES22 as _MESSAGES22  # noqa: E402
for _part in (_STAFF22, _MESSAGES22):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff23 import STAFF23 as _STAFF23, MESSAGES23 as _MESSAGES23  # noqa: E402
for _part in (_STAFF23, _MESSAGES23):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff24 import STAFF24 as _STAFF24, MESSAGES24 as _MESSAGES24  # noqa: E402
for _part in (_STAFF24, _MESSAGES24):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff25 import STAFF25 as _STAFF25, MESSAGES25 as _MESSAGES25  # noqa: E402
for _part in (_STAFF25, _MESSAGES25):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff26 import STAFF26 as _STAFF26, MESSAGES26 as _MESSAGES26  # noqa: E402
for _part in (_STAFF26, _MESSAGES26):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff27 import STAFF27 as _STAFF27, MESSAGES27 as _MESSAGES27  # noqa: E402
for _part in (_STAFF27, _MESSAGES27):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff28 import STAFF28 as _STAFF28, MESSAGES28 as _MESSAGES28  # noqa: E402
for _part in (_STAFF28, _MESSAGES28):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff29 import STAFF29 as _STAFF29, MESSAGES29 as _MESSAGES29  # noqa: E402
for _part in (_STAFF29, _MESSAGES29):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
from .i18n_fr_staff30 import STAFF30 as _STAFF30, MESSAGES30 as _MESSAGES30  # noqa: E402
from .i18n_fr_staff31 import STAFF31 as _STAFF31, MESSAGES31 as _MESSAGES31  # noqa: E402
from .i18n_fr_staff32 import STAFF32 as _STAFF32, MESSAGES32 as _MESSAGES32  # noqa: E402
from .i18n_fr_staff33 import STAFF33 as _STAFF33, MESSAGES33 as _MESSAGES33  # noqa: E402
from .i18n_fr_staff34 import STAFF34 as _STAFF34, MESSAGES34 as _MESSAGES34  # noqa: E402
from .i18n_fr_staff35 import STAFF35 as _STAFF35, MESSAGES35 as _MESSAGES35  # noqa: E402
from .i18n_fr_staff36 import STAFF36 as _STAFF36, MESSAGES36 as _MESSAGES36  # noqa: E402
from .i18n_fr_staff37 import STAFF37 as _STAFF37, MESSAGES37 as _MESSAGES37  # noqa: E402
from .i18n_fr_staff38 import STAFF38 as _STAFF38, MESSAGES38 as _MESSAGES38  # noqa: E402
from .i18n_fr_staff39 import STAFF39 as _STAFF39, MESSAGES39 as _MESSAGES39  # noqa: E402
from .i18n_fr_staff40 import STAFF40 as _STAFF40, MESSAGES40 as _MESSAGES40  # noqa: E402
from .i18n_fr_staff41 import STAFF41 as _STAFF41, MESSAGES41 as _MESSAGES41  # noqa: E402
from .i18n_fr_staff42 import STAFF42 as _STAFF42, MESSAGES42 as _MESSAGES42  # noqa: E402
from .i18n_fr_staff43 import STAFF43 as _STAFF43, MESSAGES43 as _MESSAGES43  # noqa: E402
from .i18n_fr_staff44 import STAFF44 as _STAFF44, MESSAGES44 as _MESSAGES44  # noqa: E402
from .i18n_fr_staff45 import STAFF45 as _STAFF45, MESSAGES45 as _MESSAGES45  # noqa: E402
from .i18n_fr_staff46 import STAFF46 as _STAFF46, MESSAGES46 as _MESSAGES46  # noqa: E402
from .i18n_fr_staff47 import STAFF47 as _STAFF47, MESSAGES47 as _MESSAGES47  # noqa: E402
from .i18n_fr_staff48 import STAFF48 as _STAFF48, MESSAGES48 as _MESSAGES48  # noqa: E402
from .i18n_fr_staff49 import STAFF49 as _STAFF49, MESSAGES49 as _MESSAGES49  # noqa: E402
from .i18n_fr_staff50 import STAFF50 as _STAFF50, MESSAGES50 as _MESSAGES50  # noqa: E402
from .i18n_fr_staff51 import STAFF51 as _STAFF51, MESSAGES51 as _MESSAGES51  # noqa: E402
from .i18n_fr_staff52 import STAFF52 as _STAFF52, MESSAGES52 as _MESSAGES52  # noqa: E402
from .i18n_fr_staff53 import STAFF53 as _STAFF53, MESSAGES53 as _MESSAGES53  # noqa: E402
from .i18n_fr_staff54 import STAFF54 as _STAFF54, MESSAGES54 as _MESSAGES54  # noqa: E402
from .i18n_fr_staff55 import STAFF55 as _STAFF55, MESSAGES55 as _MESSAGES55  # noqa: E402
from .i18n_fr_staff56 import STAFF56 as _STAFF56, MESSAGES56 as _MESSAGES56  # noqa: E402
from .i18n_fr_staff57 import STAFF57 as _STAFF57, MESSAGES57 as _MESSAGES57  # noqa: E402
from .i18n_fr_staff58 import STAFF58 as _STAFF58, MESSAGES58 as _MESSAGES58  # noqa: E402
from .i18n_fr_staff59 import STAFF59 as _STAFF59, MESSAGES59 as _MESSAGES59  # noqa: E402
from .i18n_fr_staff60 import STAFF60 as _STAFF60, MESSAGES60 as _MESSAGES60  # noqa: E402
from .i18n_fr_staff61 import STAFF61 as _STAFF61, MESSAGES61 as _MESSAGES61  # noqa: E402
from .i18n_fr_staff62 import STAFF62 as _STAFF62, MESSAGES62 as _MESSAGES62  # noqa: E402
from .i18n_fr_staff63 import STAFF63 as _STAFF63, MESSAGES63 as _MESSAGES63  # noqa: E402
from .i18n_fr_staff64 import STAFF64 as _STAFF64, MESSAGES64 as _MESSAGES64  # noqa: E402
from .i18n_fr_staff65 import STAFF65 as _STAFF65, MESSAGES65 as _MESSAGES65  # noqa: E402
from .i18n_fr_staff66 import STAFF66 as _STAFF66, MESSAGES66 as _MESSAGES66  # noqa: E402
from .i18n_fr_staff67 import STAFF67 as _STAFF67, MESSAGES67 as _MESSAGES67  # noqa: E402
from .i18n_fr_staff68 import STAFF68 as _STAFF68, MESSAGES68 as _MESSAGES68  # noqa: E402
from .i18n_fr_staff69 import STAFF69 as _STAFF69, MESSAGES69 as _MESSAGES69  # noqa: E402
from .i18n_fr_staff70 import STAFF70 as _STAFF70, MESSAGES70 as _MESSAGES70  # noqa: E402
from .i18n_fr_staff71 import STAFF71 as _STAFF71, MESSAGES71 as _MESSAGES71  # noqa: E402
from .i18n_fr_staff72 import STAFF72 as _STAFF72, MESSAGES72 as _MESSAGES72  # noqa: E402
from .i18n_fr_staff73 import STAFF73 as _STAFF73, MESSAGES73 as _MESSAGES73  # noqa: E402
from .i18n_fr_staff74 import STAFF74 as _STAFF74, MESSAGES74 as _MESSAGES74  # noqa: E402
from .i18n_fr_staff75 import STAFF75 as _STAFF75, MESSAGES75 as _MESSAGES75  # noqa: E402
from .i18n_fr_staff76 import STAFF76 as _STAFF76, MESSAGES76 as _MESSAGES76  # noqa: E402
from .i18n_fr_staff77 import STAFF77 as _STAFF77, MESSAGES77 as _MESSAGES77  # noqa: E402
from .i18n_fr_staff78 import STAFF78 as _STAFF78, MESSAGES78 as _MESSAGES78  # noqa: E402
from .i18n_fr_staff79 import STAFF79 as _STAFF79, MESSAGES79 as _MESSAGES79  # noqa: E402
from .i18n_fr_staff80 import STAFF80 as _STAFF80, MESSAGES80 as _MESSAGES80  # noqa: E402
from .i18n_fr_staff83 import STAFF83 as _STAFF83, MESSAGES83 as _MESSAGES83  # noqa: E402
from .i18n_fr_staff84 import STAFF84 as _STAFF84, MESSAGES84 as _MESSAGES84  # noqa: E402
from .i18n_fr_staff85 import STAFF85 as _STAFF85, MESSAGES85 as _MESSAGES85  # noqa: E402
from .i18n_fr_staff86 import STAFF86 as _STAFF86, MESSAGES86 as _MESSAGES86  # noqa: E402
from .i18n_fr_staff87 import STAFF87 as _STAFF87, MESSAGES87 as _MESSAGES87  # noqa: E402
from .i18n_fr_staff88 import STAFF88 as _STAFF88, MESSAGES88 as _MESSAGES88  # noqa: E402
from .i18n_fr_staff89 import STAFF89 as _STAFF89, MESSAGES89 as _MESSAGES89  # noqa: E402
from .i18n_fr_staff81 import STAFF81 as _STAFF81, MESSAGES81 as _MESSAGES81  # noqa: E402
from .i18n_fr_staff82 import STAFF82 as _STAFF82, MESSAGES82 as _MESSAGES82  # noqa: E402
from .i18n_fr_staff128 import STAFF128 as _STAFF128, MESSAGES128 as _MESSAGES128  # noqa: E402
from .i18n_fr_staff129 import STAFF129 as _STAFF129, MESSAGES129 as _MESSAGES129  # noqa: E402
from .i18n_fr_staff130 import STAFF130 as _STAFF130, MESSAGES130 as _MESSAGES130  # noqa: E402
from .i18n_fr_staff131 import STAFF131 as _STAFF131, MESSAGES131 as _MESSAGES131  # noqa: E402
from .i18n_fr_staff132 import STAFF132 as _STAFF132, MESSAGES132 as _MESSAGES132  # noqa: E402
from .i18n_fr_staff133 import STAFF133 as _STAFF133, MESSAGES133 as _MESSAGES133  # noqa: E402
from .i18n_fr_staff143 import STAFF143 as _STAFF143, MESSAGES143 as _MESSAGES143  # noqa: E402
from .i18n_fr_staff90 import STAFF90 as _STAFF90, MESSAGES90 as _MESSAGES90  # noqa: E402
from .i18n_fr_staff91 import STAFF91 as _STAFF91, MESSAGES91 as _MESSAGES91  # noqa: E402
from .i18n_fr_staff92 import STAFF92 as _STAFF92, MESSAGES92 as _MESSAGES92  # noqa: E402
from .i18n_fr_staff93 import STAFF93 as _STAFF93, MESSAGES93 as _MESSAGES93  # noqa: E402
from .i18n_fr_staff94 import STAFF94 as _STAFF94, MESSAGES94 as _MESSAGES94  # noqa: E402
from .i18n_fr_staff95 import STAFF95 as _STAFF95, MESSAGES95 as _MESSAGES95  # noqa: E402
from .i18n_fr_staff96 import STAFF96 as _STAFF96, MESSAGES96 as _MESSAGES96  # noqa: E402
from .i18n_fr_staff97 import STAFF97 as _STAFF97, MESSAGES97 as _MESSAGES97  # noqa: E402
from .i18n_fr_staff98 import STAFF98 as _STAFF98, MESSAGES98 as _MESSAGES98  # noqa: E402
from .i18n_fr_staff99 import STAFF99 as _STAFF99, MESSAGES99 as _MESSAGES99  # noqa: E402
from .i18n_fr_staff100 import STAFF100 as _STAFF100, MESSAGES100 as _MESSAGES100  # noqa: E402
from .i18n_fr_staff101 import STAFF101 as _STAFF101, MESSAGES101 as _MESSAGES101  # noqa: E402
from .i18n_fr_staff102 import STAFF102 as _STAFF102, MESSAGES102 as _MESSAGES102  # noqa: E402
from .i18n_fr_staff103 import STAFF103 as _STAFF103, MESSAGES103 as _MESSAGES103  # noqa: E402
from .i18n_fr_staff104 import STAFF104 as _STAFF104, MESSAGES104 as _MESSAGES104  # noqa: E402
from .i18n_fr_staff105 import STAFF105 as _STAFF105, MESSAGES105 as _MESSAGES105  # noqa: E402
from .i18n_fr_staff106 import STAFF106 as _STAFF106, MESSAGES106 as _MESSAGES106  # noqa: E402
from .i18n_fr_staff107 import STAFF107 as _STAFF107, MESSAGES107 as _MESSAGES107  # noqa: E402
from .i18n_fr_staff108 import STAFF108 as _STAFF108, MESSAGES108 as _MESSAGES108  # noqa: E402
from .i18n_fr_staff109 import STAFF109 as _STAFF109, MESSAGES109 as _MESSAGES109  # noqa: E402
from .i18n_fr_staff110 import STAFF110 as _STAFF110, MESSAGES110 as _MESSAGES110  # noqa: E402
from .i18n_fr_staff111 import STAFF111 as _STAFF111, MESSAGES111 as _MESSAGES111  # noqa: E402
from .i18n_fr_staff112 import STAFF112 as _STAFF112, MESSAGES112 as _MESSAGES112  # noqa: E402
from .i18n_fr_staff113 import STAFF113 as _STAFF113, MESSAGES113 as _MESSAGES113  # noqa: E402
from .i18n_fr_staff114 import STAFF114 as _STAFF114, MESSAGES114 as _MESSAGES114  # noqa: E402
from .i18n_fr_staff115 import STAFF115 as _STAFF115, MESSAGES115 as _MESSAGES115  # noqa: E402
from .i18n_fr_staff116 import STAFF116 as _STAFF116, MESSAGES116 as _MESSAGES116  # noqa: E402
from .i18n_fr_staff117 import STAFF117 as _STAFF117, MESSAGES117 as _MESSAGES117  # noqa: E402
from .i18n_fr_staff118 import STAFF118 as _STAFF118, MESSAGES118 as _MESSAGES118  # noqa: E402
from .i18n_fr_staff119 import STAFF119 as _STAFF119, MESSAGES119 as _MESSAGES119  # noqa: E402
from .i18n_fr_staff120 import STAFF120 as _STAFF120, MESSAGES120 as _MESSAGES120  # noqa: E402
from .i18n_fr_staff121 import STAFF121 as _STAFF121, MESSAGES121 as _MESSAGES121  # noqa: E402
from .i18n_fr_staff122 import STAFF122 as _STAFF122, MESSAGES122 as _MESSAGES122  # noqa: E402
from .i18n_fr_staff123 import STAFF123 as _STAFF123, MESSAGES123 as _MESSAGES123  # noqa: E402
from .i18n_fr_staff124 import STAFF124 as _STAFF124, MESSAGES124 as _MESSAGES124  # noqa: E402
from .i18n_fr_staff125 import STAFF125 as _STAFF125, MESSAGES125 as _MESSAGES125  # noqa: E402
from .i18n_fr_staff126 import STAFF126 as _STAFF126, MESSAGES126 as _MESSAGES126  # noqa: E402
from .i18n_fr_staff127 import STAFF127 as _STAFF127, MESSAGES127 as _MESSAGES127  # noqa: E402
from .i18n_fr_staff134 import STAFF134 as _STAFF134, MESSAGES134 as _MESSAGES134  # noqa: E402
from .i18n_fr_staff135 import STAFF135 as _STAFF135, MESSAGES135 as _MESSAGES135  # noqa: E402
from .i18n_fr_staff136 import STAFF136 as _STAFF136, MESSAGES136 as _MESSAGES136  # noqa: E402
from .i18n_fr_staff137 import STAFF137 as _STAFF137, MESSAGES137 as _MESSAGES137  # noqa: E402
from .i18n_fr_staff138 import STAFF138 as _STAFF138, MESSAGES138 as _MESSAGES138  # noqa: E402
from .i18n_fr_staff139 import STAFF139 as _STAFF139, MESSAGES139 as _MESSAGES139  # noqa: E402
from .i18n_fr_staff140 import STAFF140 as _STAFF140, MESSAGES140 as _MESSAGES140  # noqa: E402
from .i18n_fr_staff141 import STAFF141 as _STAFF141, MESSAGES141 as _MESSAGES141  # noqa: E402
from .i18n_fr_staff142 import STAFF142 as _STAFF142, MESSAGES142 as _MESSAGES142  # noqa: E402
from .i18n_fr_staff144 import STAFF144 as _STAFF144, MESSAGES144 as _MESSAGES144  # noqa: E402
from .i18n_fr_staff145 import STAFF145 as _STAFF145, MESSAGES145 as _MESSAGES145  # noqa: E402
from .i18n_fr_staff146 import STAFF146 as _STAFF146, MESSAGES146 as _MESSAGES146  # noqa: E402
from .i18n_fr_staff147 import STAFF147 as _STAFF147, MESSAGES147 as _MESSAGES147  # noqa: E402
from .i18n_fr_staff148 import STAFF148 as _STAFF148, MESSAGES148 as _MESSAGES148  # noqa: E402
from .i18n_fr_staff149 import STAFF149 as _STAFF149, MESSAGES149 as _MESSAGES149  # noqa: E402
from .i18n_fr_staff150 import STAFF150 as _STAFF150, MESSAGES150 as _MESSAGES150  # noqa: E402
from .i18n_fr_staff151 import STAFF151 as _STAFF151, MESSAGES151 as _MESSAGES151  # noqa: E402
from .i18n_fr_staff152 import STAFF152 as _STAFF152, MESSAGES152 as _MESSAGES152  # noqa: E402
from .i18n_fr_staff153 import STAFF153 as _STAFF153, MESSAGES153 as _MESSAGES153  # noqa: E402
from .i18n_fr_staff154 import STAFF154 as _STAFF154, MESSAGES154 as _MESSAGES154  # noqa: E402
from .i18n_fr_staff155 import STAFF155 as _STAFF155, MESSAGES155 as _MESSAGES155  # noqa: E402
from .i18n_fr_staff156 import STAFF156 as _STAFF156, MESSAGES156 as _MESSAGES156  # noqa: E402
from .i18n_fr_staff157 import STAFF157 as _STAFF157, MESSAGES157 as _MESSAGES157  # noqa: E402
from .i18n_fr_staff158 import STAFF158 as _STAFF158, MESSAGES158 as _MESSAGES158  # noqa: E402
from .i18n_fr_staff159 import STAFF159 as _STAFF159, MESSAGES159 as _MESSAGES159  # noqa: E402
from .i18n_fr_staff160 import STAFF160 as _STAFF160, MESSAGES160 as _MESSAGES160  # noqa: E402
from .i18n_fr_staff161 import STAFF161 as _STAFF161, MESSAGES161 as _MESSAGES161  # noqa: E402
from .i18n_fr_staff162 import STAFF162 as _STAFF162, MESSAGES162 as _MESSAGES162  # noqa: E402
from .i18n_fr_staff196 import STAFF196 as _STAFF196, MESSAGES196 as _MESSAGES196  # noqa: E402
from .i18n_fr_staff163 import STAFF163 as _STAFF163, MESSAGES163 as _MESSAGES163  # noqa: E402
from .i18n_fr_staff164 import STAFF164 as _STAFF164, MESSAGES164 as _MESSAGES164  # noqa: E402
from .i18n_fr_staff165 import STAFF165 as _STAFF165, MESSAGES165 as _MESSAGES165  # noqa: E402
from .i18n_fr_staff166 import STAFF166 as _STAFF166, MESSAGES166 as _MESSAGES166  # noqa: E402
from .i18n_fr_staff167 import STAFF167 as _STAFF167, MESSAGES167 as _MESSAGES167  # noqa: E402
from .i18n_fr_staff168 import STAFF168 as _STAFF168, MESSAGES168 as _MESSAGES168  # noqa: E402
from .i18n_fr_staff219 import STAFF219 as _STAFF219, MESSAGES219 as _MESSAGES219  # noqa: E402
from .i18n_fr_staff171 import STAFF171 as _STAFF171, MESSAGES171 as _MESSAGES171  # noqa: E402
from .i18n_fr_staff172 import STAFF172 as _STAFF172, MESSAGES172 as _MESSAGES172  # noqa: E402
from .i18n_fr_staff173 import STAFF173 as _STAFF173, MESSAGES173 as _MESSAGES173  # noqa: E402
from .i18n_fr_staff174 import STAFF174 as _STAFF174, MESSAGES174 as _MESSAGES174  # noqa: E402
from .i18n_fr_staff175 import STAFF175 as _STAFF175, MESSAGES175 as _MESSAGES175  # noqa: E402
from .i18n_fr_staff176 import STAFF176 as _STAFF176, MESSAGES176 as _MESSAGES176  # noqa: E402
from .i18n_fr_staff177 import STAFF177 as _STAFF177, MESSAGES177 as _MESSAGES177  # noqa: E402
from .i18n_fr_staff178 import STAFF178 as _STAFF178, MESSAGES178 as _MESSAGES178  # noqa: E402
from .i18n_fr_staff179 import STAFF179 as _STAFF179, MESSAGES179 as _MESSAGES179  # noqa: E402
from .i18n_fr_staff180 import STAFF180 as _STAFF180, MESSAGES180 as _MESSAGES180  # noqa: E402
from .i18n_fr_staff181 import STAFF181 as _STAFF181, MESSAGES181 as _MESSAGES181  # noqa: E402
from .i18n_fr_staff182 import STAFF182 as _STAFF182, MESSAGES182 as _MESSAGES182  # noqa: E402
from .i18n_fr_staff183 import STAFF183 as _STAFF183, MESSAGES183 as _MESSAGES183  # noqa: E402
from .i18n_fr_staff184 import STAFF184 as _STAFF184, MESSAGES184 as _MESSAGES184  # noqa: E402
from .i18n_fr_staff185 import STAFF185 as _STAFF185, MESSAGES185 as _MESSAGES185  # noqa: E402
from .i18n_fr_staff186 import STAFF186 as _STAFF186, MESSAGES186 as _MESSAGES186  # noqa: E402
from .i18n_fr_staff187 import STAFF187 as _STAFF187, MESSAGES187 as _MESSAGES187  # noqa: E402
from .i18n_fr_staff188 import STAFF188 as _STAFF188, MESSAGES188 as _MESSAGES188  # noqa: E402
from .i18n_fr_staff189 import STAFF189 as _STAFF189, MESSAGES189 as _MESSAGES189  # noqa: E402
from .i18n_fr_staff190 import STAFF190 as _STAFF190, MESSAGES190 as _MESSAGES190  # noqa: E402
from .i18n_fr_staff191 import STAFF191 as _STAFF191, MESSAGES191 as _MESSAGES191  # noqa: E402
from .i18n_fr_staff192 import STAFF192 as _STAFF192, MESSAGES192 as _MESSAGES192  # noqa: E402
from .i18n_fr_staff193 import STAFF193 as _STAFF193, MESSAGES193 as _MESSAGES193  # noqa: E402
from .i18n_fr_staff194 import STAFF194 as _STAFF194, MESSAGES194 as _MESSAGES194  # noqa: E402
for _part in (_STAFF30, _MESSAGES30, _STAFF31, _MESSAGES31, _STAFF32, _MESSAGES32, _STAFF33, _MESSAGES33, _STAFF34, _MESSAGES34, _STAFF35, _MESSAGES35, _STAFF36, _MESSAGES36, _STAFF37, _MESSAGES37, _STAFF38, _MESSAGES38, _STAFF39, _MESSAGES39, _STAFF40, _MESSAGES40, _STAFF41, _MESSAGES41, _STAFF42, _MESSAGES42, _STAFF43, _MESSAGES43, _STAFF44, _MESSAGES44, _STAFF45, _MESSAGES45, _STAFF46, _MESSAGES46, _STAFF47, _MESSAGES47, _STAFF48, _MESSAGES48, _STAFF49, _MESSAGES49, _STAFF50, _MESSAGES50, _STAFF51, _MESSAGES51, _STAFF52, _MESSAGES52, _STAFF53, _MESSAGES53, _STAFF54, _MESSAGES54, _STAFF55, _MESSAGES55, _STAFF56, _MESSAGES56, _STAFF57, _MESSAGES57, _STAFF58, _MESSAGES58, _STAFF59, _MESSAGES59, _STAFF60, _MESSAGES60, _STAFF61, _MESSAGES61, _STAFF62, _MESSAGES62, _STAFF63, _MESSAGES63, _STAFF64, _MESSAGES64, _STAFF65, _MESSAGES65, _STAFF66, _MESSAGES66, _STAFF67, _MESSAGES67, _STAFF68, _MESSAGES68, _STAFF69, _MESSAGES69, _STAFF70, _MESSAGES70, _STAFF71, _MESSAGES71, _STAFF72, _MESSAGES72, _STAFF73, _MESSAGES73, _STAFF74, _MESSAGES74, _STAFF75, _MESSAGES75, _STAFF76, _MESSAGES76, _STAFF77, _MESSAGES77, _STAFF78, _MESSAGES78, _STAFF79, _MESSAGES79, _STAFF80, _MESSAGES80, _STAFF83, _MESSAGES83, _STAFF84, _MESSAGES84, _STAFF85, _MESSAGES85, _STAFF86, _MESSAGES86, _STAFF87, _MESSAGES87, _STAFF88, _MESSAGES88, _STAFF89, _MESSAGES89, _STAFF81, _MESSAGES81, _STAFF82, _MESSAGES82, _STAFF128, _MESSAGES128, _STAFF129, _MESSAGES129, _STAFF130, _MESSAGES130, _STAFF131, _MESSAGES131, _STAFF132, _MESSAGES132, _STAFF133, _MESSAGES133, _STAFF143, _MESSAGES143, _STAFF90, _MESSAGES90, _STAFF91, _MESSAGES91, _STAFF92, _MESSAGES92, _STAFF93, _MESSAGES93, _STAFF94, _MESSAGES94, _STAFF95, _MESSAGES95, _STAFF96, _MESSAGES96, _STAFF97, _MESSAGES97, _STAFF98, _MESSAGES98, _STAFF99, _MESSAGES99, _STAFF100, _MESSAGES100, _STAFF101, _MESSAGES101, _STAFF102, _MESSAGES102, _STAFF103, _MESSAGES103, _STAFF104, _MESSAGES104, _STAFF105, _MESSAGES105, _STAFF106, _MESSAGES106, _STAFF107, _MESSAGES107, _STAFF108, _MESSAGES108, _STAFF109, _MESSAGES109, _STAFF110, _MESSAGES110, _STAFF111, _MESSAGES111, _STAFF112, _MESSAGES112, _STAFF113, _MESSAGES113, _STAFF114, _MESSAGES114, _STAFF115, _MESSAGES115, _STAFF116, _MESSAGES116, _STAFF117, _MESSAGES117, _STAFF118, _MESSAGES118, _STAFF119, _MESSAGES119, _STAFF120, _MESSAGES120, _STAFF121, _MESSAGES121, _STAFF122, _MESSAGES122, _STAFF123, _MESSAGES123, _STAFF124, _MESSAGES124, _STAFF125, _MESSAGES125, _STAFF126, _MESSAGES126, _STAFF127, _MESSAGES127, _STAFF134, _MESSAGES134, _STAFF135, _MESSAGES135, _STAFF136, _MESSAGES136, _STAFF137, _MESSAGES137, _STAFF138, _MESSAGES138, _STAFF139, _MESSAGES139, _STAFF140, _MESSAGES140, _STAFF141, _MESSAGES141, _STAFF142, _MESSAGES142, _STAFF144, _MESSAGES144, _STAFF145, _MESSAGES145, _STAFF146, _MESSAGES146, _STAFF150, _MESSAGES150, _STAFF147, _MESSAGES147, _STAFF148, _MESSAGES148, _STAFF149, _MESSAGES149, _STAFF151, _MESSAGES151, _STAFF152, _MESSAGES152, _STAFF153, _MESSAGES153, _STAFF154, _MESSAGES154, _STAFF155, _MESSAGES155, _STAFF156, _MESSAGES156, _STAFF157, _MESSAGES157, _STAFF158, _MESSAGES158, _STAFF159, _MESSAGES159, _STAFF160, _MESSAGES160, _STAFF161, _MESSAGES161, _STAFF162, _MESSAGES162, _STAFF196, _MESSAGES196, _STAFF163, _MESSAGES163, _STAFF164, _MESSAGES164, _STAFF165, _MESSAGES165, _STAFF166, _MESSAGES166, _STAFF167, _MESSAGES167, _STAFF168, _MESSAGES168, _STAFF219, _MESSAGES219, _STAFF171, _MESSAGES171, _STAFF172, _MESSAGES172, _STAFF173, _MESSAGES173, _STAFF174, _MESSAGES174, _STAFF175, _MESSAGES175, _STAFF176, _MESSAGES176, _STAFF177, _MESSAGES177, _STAFF178, _MESSAGES178, _STAFF179, _MESSAGES179, _STAFF180, _MESSAGES180, _STAFF181, _MESSAGES181, _STAFF182, _MESSAGES182, _STAFF183, _MESSAGES183, _STAFF184, _MESSAGES184, _STAFF185, _MESSAGES185, _STAFF186, _MESSAGES186, _STAFF187, _MESSAGES187, _STAFF188, _MESSAGES188, _STAFF189, _MESSAGES189, _STAFF190, _MESSAGES190, _STAFF191, _MESSAGES191, _STAFF192, _MESSAGES192, _STAFF193, _MESSAGES193, _STAFF194, _MESSAGES194):
    _clash = sorted(k for k in _part if k in _FR and _FR[k] != _part[k])
    if _clash:
        raise RuntimeError("French wording given twice with different text: %s" % _clash)
    _FR.update(_part)
# Plain messages and errors raised in the code (not in templates). tests.test_v10 checks each is still in the code.
MESSAGE_KEYS = set(_STAFF7) | set(_MESSAGES8) | set(_MESSAGES9) | set(_MESSAGES10) | set(_MESSAGES11) | set(_MESSAGES12) | set(_MESSAGES13) | set(_MESSAGES14) | set(_MESSAGES15) | set(_MESSAGES16) | set(_MESSAGES17) | set(_MESSAGES18) | set(_MESSAGES19) | set(_MESSAGES20) | set(_MESSAGES21) | set(_MESSAGES22) | set(_MESSAGES23) | set(_MESSAGES24) | set(_MESSAGES25) | set(_MESSAGES26) | set(_MESSAGES27) | set(_MESSAGES28) | set(_MESSAGES29) | set(_MESSAGES30) | set(_MESSAGES31) | set(_MESSAGES32) | set(_MESSAGES33) | set(_MESSAGES34) | set(_MESSAGES35) | set(_MESSAGES36) | set(_MESSAGES37) | set(_MESSAGES38) | set(_MESSAGES39) | set(_MESSAGES40) | set(_MESSAGES41) | set(_MESSAGES42) | set(_MESSAGES43) | set(_MESSAGES44) | set(_MESSAGES45) | set(_MESSAGES46) | set(_MESSAGES47) | set(_MESSAGES48) | set(_MESSAGES49) | set(_MESSAGES50) | set(_MESSAGES51) | set(_MESSAGES52) | set(_MESSAGES53) | set(_MESSAGES54) | set(_MESSAGES55) | set(_MESSAGES56) | set(_MESSAGES57) | set(_MESSAGES58) | set(_MESSAGES59) | set(_MESSAGES60) | set(_MESSAGES62) | set(_MESSAGES63) | set(_MESSAGES64) | set(_MESSAGES65) | set(_MESSAGES66) | set(_MESSAGES67) | set(_MESSAGES68) | set(_MESSAGES69) | set(_MESSAGES70) | set(_MESSAGES71) | set(_MESSAGES72) | set(_MESSAGES73) | set(_MESSAGES74) | set(_MESSAGES75) | set(_MESSAGES76) | set(_MESSAGES77) | set(_MESSAGES78) | set(_MESSAGES79) | set(_MESSAGES80) | set(_MESSAGES83) | set(_MESSAGES84) | set(_MESSAGES85) | set(_MESSAGES86) | set(_MESSAGES87) | set(_MESSAGES88) | set(_MESSAGES89) | set(_MESSAGES81) | set(_MESSAGES82) | set(_MESSAGES128) | set(_MESSAGES129) | set(_MESSAGES130) | set(_MESSAGES131) | set(_MESSAGES132) | set(_MESSAGES133) | set(_MESSAGES143) | set(_MESSAGES90) | set(_MESSAGES91) | set(_MESSAGES92) | set(_MESSAGES93) | set(_MESSAGES94) | set(_MESSAGES95) | set(_MESSAGES96) | set(_MESSAGES97) | set(_MESSAGES98) | set(_MESSAGES99) | set(_MESSAGES100) | set(_MESSAGES101) | set(_MESSAGES102) | set(_MESSAGES103) | set(_MESSAGES104) | set(_MESSAGES105) | set(_MESSAGES106) | set(_MESSAGES107) | set(_MESSAGES108) | set(_MESSAGES109) | set(_MESSAGES110) | set(_MESSAGES111) | set(_MESSAGES112) | set(_MESSAGES113) | set(_MESSAGES114) | set(_MESSAGES115) | set(_MESSAGES116) | set(_MESSAGES117) | set(_MESSAGES118) | set(_MESSAGES119) | set(_MESSAGES120) | set(_MESSAGES121) | set(_MESSAGES122) | set(_MESSAGES123) | set(_MESSAGES124) | set(_MESSAGES125) | set(_MESSAGES126) | set(_MESSAGES127) | set(_MESSAGES134) | set(_MESSAGES135) | set(_MESSAGES136) | set(_MESSAGES137) | set(_MESSAGES138) | set(_MESSAGES139) | set(_MESSAGES140) | set(_MESSAGES141) | set(_MESSAGES142) | set(_MESSAGES144) | set(_MESSAGES145) | set(_MESSAGES146) | set(_MESSAGES150) | set(_MESSAGES147) | set(_MESSAGES148) | set(_MESSAGES149) | set(_MESSAGES151) | set(_MESSAGES152) | set(_MESSAGES153) | set(_MESSAGES154) | set(_MESSAGES155) | set(_MESSAGES156) | set(_MESSAGES157) | set(_MESSAGES158) | set(_MESSAGES159) | set(_MESSAGES160) | set(_MESSAGES161) | set(_MESSAGES162) | set(_MESSAGES196) | set(_MESSAGES163) | set(_MESSAGES164) | set(_MESSAGES165) | set(_MESSAGES166) | set(_MESSAGES167) | set(_MESSAGES168) | set(_MESSAGES219) | set(_MESSAGES171) | set(_MESSAGES172) | set(_MESSAGES173) | set(_MESSAGES174) | set(_MESSAGES175) | set(_MESSAGES176) | set(_MESSAGES177) | set(_MESSAGES178) | set(_MESSAGES179) | set(_MESSAGES180) | set(_MESSAGES181) | set(_MESSAGES182) | set(_MESSAGES183) | set(_MESSAGES184) | set(_MESSAGES185) | set(_MESSAGES186) | set(_MESSAGES187) | set(_MESSAGES188) | set(_MESSAGES189) | set(_MESSAGES190) | set(_MESSAGES191) | set(_MESSAGES192) | set(_MESSAGES193) | set(_MESSAGES194)

FR = {k: _typography(v) for k, v in _FR.items()}
STARTERS_FR = {k: _typography(v) for k, v in STARTERS_FR.items()}
