# Atelier LTI 1.3 facultatif

Candidat 20.0.1.1.0 pour Odoo 20 Community. Le module training_elearning_lti dépend de training_elearning seul côté Odoo. Il ajoute une activité facultative, des droits de configuration et de support par société, une initiation OIDC et un lancement Resource Link signé. Le contrôle des droits et des prérequis reste dans Odoo. Les données temporaires sont partagées dans PostgreSQL. Aucune modification du lecteur interactif ou du cœur.

Installer les dépendances du manifeste dans le même environnement pour le web, les tâches et les mises à jour. La distribution interne lti1p3platform est obligatoire. Vérifier les sept exigences depuis Odoo avant installation. Fournir les clés par montage en lecture seule dans /run/secrets/lti. Ne versionner aucune clé. La configuration reste désactivée jusqu’au contrôle de l’origine HTTPS, de la société, de la clé publiée, du client, des redirections et du déploiement.

L’apprenant lance depuis le chapitre. L’ouverture ne valide ni leçon ni compétence. Planifier la remise et la solution de repli séparément. Aucun service de notes, annuaire, Deep Linking ou enregistrement dynamique. Le stockage du travail relève de l’outil.

## Revue

Tester une base vide, une base avec les modules de vente et une copie du périmètre DEV complet. Vérifier prérequis, plan figé, séparation des sociétés, révocation, rejeu, rotation, conservation des données et retour. Sur base isolée, limiter les traces HTTP avant les tests, utiliser --log-handler=werkzeug:WARNING et --log-handler=odoo.http.server:WARNING. Cibler les tests du module avec --test-tags=/training_elearning_lti. Compléter par le contrôle des ventes et des lecteurs avec et sans module. Le test HTTP simule la réponse de l’outil. Vérifier séparément l’interopérabilité HTTPS.
