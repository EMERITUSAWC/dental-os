"""French for version 0.301: claims from the old system still waiting for payment."""

STAFF300 = {
    "Claims waiting for payment": "Demandes de remboursement en attente de paiement",
    "treatment lines named on claims from the old system were not found here, or were already on another claim, so those claims came in without them. Check each claim against the old system before the payer pays.": "lignes de soins citées sur des demandes de l'ancien logiciel n'ont pas été trouvées ici, ou figuraient déjà sur une autre demande : ces demandes ont été reprises sans elles. Vérifiez chaque demande dans l'ancien logiciel avant le paiement de l'organisme.",
    "Claims sent in the old system and still waiting for payment come in too, from a claims file or FHIR Claim resources, so the money is recorded against them when the payer pays.": "Les demandes envoyées depuis l'ancien logiciel et encore en attente de paiement sont aussi reprises, depuis un fichier de demandes ou des ressources FHIR Claim, pour que l'argent y soit rattaché quand l'organisme paie.",
}

MESSAGES300 = {
    "Claims already paid in full": "Demandes déjà payées en totalité",
    "Claims the payer has already answered in full": "Demandes auxquelles l'organisme a déjà répondu en totalité",
    "Claims never sent to the payer": "Demandes jamais envoyées à l'organisme",
    "Claims rejected, cancelled or entered in error": "Demandes rejetées, annulées ou saisies par erreur",
    "Pre-authorisations and estimates, not claims": "Accords préalables et devis, pas des demandes",
    "A claim whose status is not known. Give sent, partly paid, paid or rejected.": "Une demande d'état inconnu. Indiquez envoyée, payée en partie, payée ou rejetée.",
    "A claim needs the payer's name.": "Une demande doit indiquer le nom de l'organisme payeur.",
    "A claim in another currency. Bring it in by hand.": "Une demande dans une autre devise. Saisissez-la à la main.",
    "An amount on the claim is not a number.": "Un montant de la demande n'est pas un nombre.",
    "A claim needs an amount claimed above zero, and no amount below zero.": "Une demande doit avoir un montant demandé supérieur à zéro, et aucun montant négatif.",
    "The amount expected is more than the amount claimed.": "Le montant attendu dépasse le montant demandé.",
    "A claim needs the day it was sent.": "Une demande doit indiquer le jour de son envoi.",
}
