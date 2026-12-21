"""French for version 0.228: ward rotas (copy a week, swap shifts)."""

STAFF177 = {
    "and": "et",
    "Swap": "Échanger",
    "Copy the shifts": "Copier les postes",
    "Rota": "Planning",
    "to the next": "sur les",
    "Each shift that starts in those 7 days is copied a week on, with the same person, role and times. A copy that would clash with a shift the person already has, or start more than 62 days ahead, is left out.":
        "Chaque poste qui commence dans ces 7 jours est copié une semaine plus tard, avec la même personne, le même rôle et les mêmes heures. Une copie qui chevaucherait un poste déjà attribué à la personne, ou commencerait plus de 62 jours à l'avance, est laissée de côté.",
    "%(n)s week(s)": "%(n)s semaine(s) suivante(s)",
    "Recent swaps": "Échanges récents",
    "%(a)s and %(b)s swapped shifts starting %(s1)s and %(s2)s": "%(a)s et %(b)s ont échangé les postes commençant le %(s1)s et le %(s2)s",
    "Copy the week starting": "Copier la semaine commençant le",
    "Swap the people on": "Échanger les personnes des postes",
}

MESSAGES177 = {
    "%(a)s shifts copied. Left out: %(c)s that would clash, %(f)s too far ahead.":
        "%(a)s postes copiés. Laissés de côté : %(c)s qui se chevaucheraient, %(f)s trop loin à l'avance.",
    "Give the first day of the week to copy as 2026-12-31.": "Indiquez le premier jour de la semaine à copier sous la forme 2026-12-31.",
    "Copy to 1, 2, 3 or 4 weeks.": "Copiez sur 1, 2, 3 ou 4 semaines.",
    "That week has no shifts on this ward to copy.": "Cette semaine n'a aucun poste à copier dans ce service.",
    "Pick two different shifts to swap.": "Choisissez deux postes différents à échanger.",
    "A cancelled shift cannot be swapped.": "Un poste annulé ne peut pas être échangé.",
    "Both shifts are the same person's.": "Les deux postes sont ceux de la même personne.",
    "Only shifts of the same role can be swapped.": "Seuls des postes du même rôle peuvent être échangés.",
    "A shift that has ended cannot be swapped.": "Un poste terminé ne peut pas être échangé.",
    "After the swap one of them would be on two shifts at once.": "Après l'échange, l'une des deux personnes aurait deux postes en même temps.",
    "The shifts are swapped.": "Les postes sont échangés.",
}
