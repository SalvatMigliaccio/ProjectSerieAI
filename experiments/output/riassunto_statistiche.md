# Tiri e angoli: modello contro medie mobili

Serie A 2324, 2425, 2526, 1140 partite, 2280 righe-squadra, blocchi mensili, training Big 5. Differenza = modello - baseline (negativa = meglio il modello), bootstrap a cluster sulla giornata.

| statistica | media reale | MAE baseline | MAE modello | devianza baseline | devianza modello | differenza | IC 95% | verdetto |
|---|---|---|---|---|---|---|---|---|
| shots | 12.38 | 3.711 | 3.425 | 1.7879 | 1.5407 | -0.2473 | [-0.3110, -0.1842] | in pagina come previsione |
| shots_on_target | 4.07 | 1.733 | 1.629 | 1.2162 | 1.1038 | -0.1123 | [-0.1413, -0.0842] | in pagina come previsione |
| corners | 4.63 | 2.145 | 2.054 | 1.6293 | 1.4904 | -0.1389 | [-0.1774, -0.1019] | in pagina come previsione |
