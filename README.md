# Ordini dal sito

Ogni file in `ordini/` è un ordine manuale inviato dalla dashboard web (soldi finti).
Quando arriva un ordine, il workflow `ordine.yml` fa partire subito il bot del ramo `main`,
che lo esegue sul portafoglio manuale e ne registra l'esito.
