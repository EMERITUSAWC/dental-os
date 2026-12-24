"""French for version 0.234: visits and ward stays from the old system."""

STAFF183 = {
    "Visits and ward stays": "Visites et séjours en service",
    "people still on a ward in the old system came in as here now with no bed, because the ward or bed was not found here or was not free. Give each a bed on the ward board.": "personnes encore dans un service dans l'ancien logiciel ont été reprises comme présentes, sans lit, car le service ou le lit n'a pas été trouvé ici ou n'était pas libre. Donnez un lit à chacune sur le tableau du service.",
    "From a hospital system: a FHIR R4 bulk export (NDJSON files, or a ZIP of them) brings in people, their allergies, current medicines, diagnoses with ICD-10 codes, lab results, vital signs, visits and imaging reports. People still on a ward are put in their bed when the ward and bed have the same names here.": "Depuis un logiciel hospitalier : un export FHIR R4 en masse (fichiers NDJSON, ou un ZIP de ces fichiers) reprend les personnes, leurs allergies, leurs médicaments en cours, leurs diagnostics avec codes CIM-10, leurs résultats de laboratoire, leurs constantes, leurs visites et leurs comptes rendus d'imagerie. Les personnes encore dans un service sont mises dans leur lit quand le service et le lit portent le même nom ici.",
}

MESSAGES183 = {
    "Visits cancelled or entered in error": "Visites annulées ou saisies par erreur",
    "Visits still to come or with an unknown status": "Visites à venir ou d'état inconnu",
    "A visit whose kind is not known. Give outpatient, day case, inpatient or emergency.": "Une visite de type inconnu. Indiquez consultation externe, hôpital de jour, hospitalisation ou urgence.",
    "A visit with no start date.": "Une visite sans date de début.",
    "A visit that ends before it starts.": "Une visite qui se termine avant de commencer.",
    "Emergency visits with no triage level from 1 to 5": "Passages aux urgences sans niveau de tri de 1 à 5",
    "A finished visit with no end time.": "Une visite terminée sans heure de fin.",
    "An outpatient or emergency visit still open in the old system. Finish it there or register it here by hand.": "Une consultation externe ou un passage aux urgences encore ouvert dans l'ancien logiciel. Terminez-le là-bas ou enregistrez-le ici à la main.",
    "This person already has a visit open here of the same kind.": "Cette personne a déjà une visite ouverte ici du même type.",
}
