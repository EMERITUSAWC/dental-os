"""French for version 0.218: the clinic's own late-start limit in theatre."""

STAFF168 = {
    "Each theatre and its cases for the day, in time order. A case is booked from the person's theatre page. A booked case is late when the planned start was more than %(m)s minutes ago.":
        "Chaque salle et ses interventions du jour, dans l'ordre horaire. Une intervention se programme depuis la page bloc de la personne. Une intervention programmée est en retard quand le début prévu date de plus de %(m)s minutes.",
    "Every case planned from the first day to the last day, both included. A late start is an operation that began more than %(m)s minutes after its planned time. An overrun is an operation that took longer than planned.":
        "Toutes les interventions prévues du premier au dernier jour, inclus. Un début tardif est une opération commencée plus de %(m)s minutes après l'heure prévue. Un dépassement est une opération plus longue que prévu.",
    "Capped use counts the time a person was in the theatre only inside the session, as a share of the session's planned time, so an overrun does not make a list look fuller. A late start is a first person brought in more than %(m)s minutes after the session began; an early finish is a last person out more than %(m)s minutes before it ended.":
        "L'occupation plafonnée ne compte le temps passé en salle qu'à l'intérieur de la vacation, en part du temps prévu, pour qu'un dépassement ne fasse pas paraître la liste plus remplie. Un début tardif est une première personne entrée plus de %(m)s minutes après le début de la vacation ; une fin précoce est une dernière personne sortie plus de %(m)s minutes avant sa fin.",
    "A booked case, an operation or a session counts as starting late after this many minutes. Leave it blank to use 15.":
        "Une intervention programmée, une opération ou une vacation est considérée comme commencée en retard après ce nombre de minutes. Laissez vide pour utiliser 15.",
}

MESSAGES168 = {
    "Only a manager can set the late-start limit.": "Seul un responsable peut fixer le délai de début tardif.",
    "Give the late-start limit as whole minutes from 1 to 120, or leave it blank for 15.":
        "Indiquez le délai de début tardif en minutes entières de 1 à 120, ou laissez vide pour 15.",
    "The late-start limit is saved.": "Le délai de début tardif est enregistré.",
}
