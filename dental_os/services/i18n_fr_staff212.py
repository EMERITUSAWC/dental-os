"""French for version 0.212: medicine prices by day and by payer."""

STAFF212 = {
    'Prices by day and by payer': 'Prix par jour et par payeur',
    "A price that starts on a day replaces the single price from that day. A person is charged the clinic's price in force on the day the medicine is handed over, and a payer's price is used only when claiming. Before the first day, the single price above is used. Charges and claims already made never change.":
        'Un prix qui commence un jour remplace le prix unique à partir de ce jour. La personne est facturée au prix de la clinique en vigueur le jour de la remise du médicament, et le prix d’un payeur sert seulement à la demande de remboursement. Avant le premier jour, le prix unique ci-dessus est utilisé. Les facturations et les demandes déjà faites ne changent jamais.',
    'Remove the price that starts on %(d)s': 'Retirer le prix qui commence le %(d)s',
    'Day the new price starts for %(n)s': 'Jour où le nouveau prix commence pour %(n)s',
    'New price for one of %(n)s': 'Nouveau prix d’une unité de %(n)s',
    'Payer prices': 'Prix des payeurs',
    'Remove the payer price that starts on %(d)s': 'Retirer le prix du payeur qui commence le %(d)s',
    "No payer prices yet. Claims use the clinic's price.": 'Aucun prix de payeur pour le moment. Les demandes utilisent le prix de la clinique.',
    'Payer for the price of %(n)s': 'Payeur pour le prix de %(n)s',
    'Pick a payer': 'Choisir un payeur',
    'Day the payer price starts for %(n)s': 'Jour où le prix du payeur commence pour %(n)s',
    'Payer price for one of %(n)s': 'Prix du payeur pour une unité de %(n)s',
    'Save the payer price': 'Enregistrer le prix du payeur',
    'There are no payers yet. Add one under Insurance.': 'Il n’y a pas encore de payeur. Ajoutez-en un sous Assurance.',
}

MESSAGES212 = {
    'Price saved.': 'Prix enregistré.',
    'Price removed.': 'Prix retiré.',
    'Payer price saved.': 'Prix du payeur enregistré.',
    'Payer price removed.': 'Prix du payeur retiré.',
    'That price was not found.': 'Ce prix est introuvable.',
    'Enter the price of one unit.': 'Indiquez le prix d’une unité.',
    "Pick a medicine from the clinic's list.": 'Choisissez un médicament dans la liste de la clinique.',
    'Link this medicine to a stock item first, on the pharmacy set-up.': 'Liez d’abord ce médicament à un article de stock, dans la configuration de la pharmacie.',
    'Give the day the price starts, as year-month-day, for example 2026-08-01.': 'Indiquez le jour où le prix commence, sous la forme année-mois-jour, par exemple 2026-08-01.',
    'Give the day the price starts, between 2000 and 2100.': 'Indiquez le jour où le prix commence, entre 2000 et 2100.',
}
