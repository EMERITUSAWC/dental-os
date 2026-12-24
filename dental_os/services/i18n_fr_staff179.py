"""French for version 0.230: bringing a hospital's records in from a FHIR bulk export."""

STAFF179 = {
    "Current medicines": "Médicaments actuels",
    "Diagnoses (problem list)": "Diagnostics (liste des problèmes)",
    "From a hospital system: a FHIR R4 bulk export (NDJSON files, or a ZIP of them) brings in people, their allergies, their current medicines and their diagnoses with ICD-10 codes.":
        "Depuis un logiciel hospitalier : un export FHIR R4 en masse (fichiers NDJSON, ou un ZIP de ces fichiers) importe les personnes, leurs allergies, leurs médicaments actuels et leurs diagnostics avec leurs codes CIM-10.",
}

MESSAGES179 = {
    "Medicines no longer taken": "Médicaments qui ne sont plus pris",
    "Medicines entered in error or never issued": "Médicaments saisis par erreur ou jamais prescrits",
    "A medicine with no name.": "Un médicament sans nom.",
    "This medicine does not fit in the medical history. Add it by hand.": "Ce médicament ne tient pas dans les antécédents médicaux. Ajoutez-le à la main.",
    "Diagnoses with no ICD-10 code": "Diagnostics sans code CIM-10",
    "Diagnoses entered in error": "Diagnostics saisis par erreur",
    "This allergy does not fit in the medical history. Add it by hand.": "Cette allergie ne tient pas dans les antécédents médicaux. Ajoutez-la à la main.",
    "An allergy with no substance named. Check it in the old system.": "Une allergie sans substance indiquée. Vérifiez-la dans l'ancien logiciel.",
}
