"""French for version 0.107: medicine batches (batch numbers, in-date dispensing, recalls)."""

STAFF64 = {
    '%(n)s in date': '%(n)s non périmés',
    'Batch number': 'Numéro de lot',
    'Batch number (when received)': 'Numéro de lot (à la réception)',
    'Everyone who was handed medicine from this batch. Nothing is sent from this page: contact people in the usual way if the batch is recalled.':
        'Toutes les personnes qui ont reçu un médicament de ce lot. Rien n’est envoyé depuis cette page : contactez les personnes par les moyens habituels si le lot est rappelé.',
    'Handed over': 'Remis',
    'Nobody has been handed medicine from this batch.': 'Personne n’a reçu de médicament de ce lot.',
    'Stock that expires first is counted as used first. Medicines are only handed over from batches that are in date and not recalled.':
        'Le stock qui périme en premier est compté comme utilisé en premier. Les médicaments ne sont remis qu’à partir de lots non périmés et non rappelés.',
    'Who received it': 'Qui l’a reçu',
    'batch': 'lot',
    'recalled': 'rappelé',
}

MESSAGES64 = {
    'A batch number goes with stock coming in.': 'Un numéro de lot accompagne le stock reçu.',
    'Only stock used, wasted or corrected can be taken from one batch.': 'Seul le stock utilisé, perdu ou corrigé peut être pris dans un lot précis.',
    'There is not that much left in that batch.': 'Il ne reste pas autant dans ce lot.',
    'That is more than was taken out of that batch.': 'C’est plus que ce qui a été pris dans ce lot.',
    'A batch number has letters, digits, dashes, dots or slashes, up to 40 characters.':
        'Un numéro de lot contient des lettres, des chiffres, des tirets, des points ou des barres obliques, 40 caractères au plus.',
    'Pick a batch of this item.': 'Choisissez un lot de cet article.',
    'There is not enough stock in date. Expired or recalled stock cannot be handed over.':
        'Il n’y a pas assez de stock non périmé. Le stock périmé ou rappelé ne peut pas être remis.',
    'There is not enough in stock.': 'Il n’y a pas assez de stock.',
    'Nothing is left in that batch.': 'Il ne reste rien dans ce lot.',
    'Only a manager can recall a batch.': 'Seul un responsable peut rappeler un lot.',
    'That batch is already recalled.': 'Ce lot est déjà rappelé.',
    'The batch is written off.': 'Le lot est mis au rebut.',
    'The batch is recalled. It will not be handed over again.': 'Le lot est rappelé. Il ne sera plus remis.',
}
