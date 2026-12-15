# Sims Genealogy Guardian

Prototype autonome de conservation et diagnostic de généalogie des Sims 4. **Pas encore installable dans le jeu.**

```sh
python guardian.py examples/previous.json examples/current.json
python -m unittest discover -s tests -v
```

Le moteur compare deux instantanés synthétiques JSON de même lignée. Aucune sauvegarde .save n'est lue ou écrite. Une disparition peut être légitime; aucune réparation automatique ni mariage inféré. Voir [architecture et qualification](docs/architecture.md).

AppFactory-managed repository; shared Project Automation retained. 
