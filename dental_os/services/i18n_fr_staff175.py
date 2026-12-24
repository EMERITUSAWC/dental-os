"""French for version 0.226: a prompt to consider a sepsis screen from a high NEWS2."""

STAFF175 = {
    "%(n)s minutes ago": "il y a %(n)s minutes",
    "Make a screen": "Faire un dépistage",
    "May need a sepsis screen": "Dépistage du sepsis peut-être nécessaire",
    "NEWS2 score from": "Score NEWS2 à partir de",
    "No screen needed": "Pas de dépistage nécessaire",
    "Nobody's latest readings reach that score without a screen.": "Aucune dernière série de mesures n'atteint ce score sans dépistage.",
    "People aged 16 or over whose latest readings score NEWS2 %(n)s or more, with no screen since. Consider whether an infection is suspected.":
        "Personnes de 16 ans ou plus dont la dernière série de mesures donne un NEWS2 de %(n)s ou plus, sans dépistage depuis. Demandez-vous si une infection est suspectée.",
    "Prompt a screen from a NEWS2 score": "Proposer un dépistage à partir d'un score NEWS2",
    "Set the NEWS2 score from your clinic's policy. Leave it blank for no prompt. For reference, the Royal College of Physicians' NEWS2 summary calls a score of 5 or more the key threshold for urgent clinical review and says to think sepsis at that score, and NICE NG253 uses 5 or 6 for moderate risk and 7 or more for high risk when an infection is suspected.":
        "Fixez le score NEWS2 selon la politique de votre clinique. Laissez vide pour ne rien proposer. À titre de référence, le résumé NEWS2 du Royal College of Physicians fait d'un score de 5 ou plus le seuil clé d'une évaluation clinique urgente et invite à penser au sepsis à ce score, et la recommandation NICE NG253 retient 5 ou 6 pour un risque modéré et 7 ou plus pour un risque élevé quand une infection est suspectée.",
    "Taken": "Mesuré",
    "Why %(name)s needs no screen": "Pourquoi %(name)s n'a pas besoin de dépistage",
    "No infection suspected": "Aucune infection suspectée",
    "Another cause already known and treated": "Une autre cause déjà connue et traitée",
    "Care at the end of life": "Soins de fin de vie",
}

MESSAGES175 = {
    "Only a manager can set when a sepsis screen is prompted.": "Seul un responsable peut fixer quand un dépistage du sepsis est proposé.",
    "Give the NEWS2 score as a whole number from 1 to 20, or leave it blank for no prompt.":
        "Indiquez le score NEWS2 en nombre entier de 1 à 20, ou laissez vide pour ne rien proposer.",
    "Only clinical staff can mark that a screen is not needed.": "Seul le personnel clinique peut indiquer qu'un dépistage n'est pas nécessaire.",
    "Pick why a screen is not needed from the list.": "Choisissez dans la liste pourquoi un dépistage n'est pas nécessaire.",
    "That set is already marked.": "Cette série est déjà marquée.",
    "The prompt setting is saved.": "Le réglage de la proposition est enregistré.",
    "The set is marked as not needing a screen.": "La série est marquée comme ne nécessitant pas de dépistage.",
}
