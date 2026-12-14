"""French for version 0.104: tariff group suggestions from diagnoses (for example the NHIS G-DRG)."""

STAFF62 = {
    'A CSV or Excel file with two columns: diagnosis and group code. Each group code must already be on the tariff list. The file is read and then deleted; it is not kept.': 'Un fichier CSV ou Excel à deux colonnes : diagnostic et code du groupe. Chaque code de groupe doit déjà figurer dans la liste des tarifs. Le fichier est lu puis supprimé ; il n’est pas conservé.',
    "A rule points a diagnosis to a tariff group, so the group is suggested when a visit or theatre case with that diagnosis is charged. A rule can name a full ICD-10 code (E11.9) or its category (E11). Staff still choose the group. No rules come with Dental OS: the official grouping is the payer's, so import or type the one your payer uses.": 'Une règle relie un diagnostic à un groupe tarifaire, pour que le groupe soit proposé quand une visite ou une intervention avec ce diagnostic est facturée. Une règle peut nommer un code CIM-10 complet (E11.9) ou sa catégorie (E11). Le personnel choisit toujours le groupe. Aucune règle n’est fournie avec Dental OS : le regroupement officiel appartient au payeur, alors importez ou saisissez celui de votre payeur.',
    'Add one rule': 'Ajouter une règle',
    'Add tariff groups first, then rules can point to them.': 'Ajoutez d’abord des groupes tarifaires ; les règles pourront ensuite y renvoyer.',
    'Already on the list': 'Déjà dans la liste',
    'Diagnosis (ICD-10 code or category)': 'Diagnostic (code ou catégorie CIM-10)',
    'Diagnosis rules': 'Règles de diagnostic',
    'Diagnosis rules for tariff groups': 'Règles de diagnostic pour les groupes tarifaires',
    'Import rules': 'Importer des règles',
    'No suggestion for %(dx)s yet.': 'Pas encore de proposition pour %(dx)s.',
    'The rules': 'Les règles',
    'charged %(n)s times with these diagnoses': 'facturé %(n)s fois avec ces diagnostics',
    'clinic rule for %(dx)s': 'règle de la clinique pour %(dx)s',
}

MESSAGES62 = {
    'A diagnosis looks like E11.9 or E11: a letter, two digits, and maybe a point and one or two more.': 'Un diagnostic ressemble à E11.9 ou E11 : une lettre, deux chiffres, puis parfois un point et un ou deux chiffres.',
    'Diagnosis rules imported.': 'Règles de diagnostic importées.',
    'No sheet or file has the two columns needed: diagnosis and group code.': 'Aucune feuille ni aucun fichier n’a les deux colonnes nécessaires : diagnostic et code du groupe.',
    'Only a manager can change the diagnosis rules.': 'Seul un responsable peut modifier les règles de diagnostic.',
    "That group code is not on the clinic's tariff list.": 'Ce code de groupe ne figure pas dans la liste des tarifs de la clinique.',
    'That rule is already on the list.': 'Cette règle est déjà dans la liste.',
    'The rule is added.': 'La règle est ajoutée.',
    'The rule is removed.': 'La règle est supprimée.',
}
