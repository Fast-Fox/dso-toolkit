# Referentiebestand uit TAM2.0-Geometrie

`Flevoland.geojson` is een ongewijzigde kopie van `Provincies/Flevoland.geojson`
uit de repository `Fast-Fox/TAM2.0-Geometrie`, commit
`13112950fff8270d106d96cf1595748f1a3e564a`. De bestanden in die repository zijn
als locatiefilter getest in de Verzoekenmonitor.

De test `RepositoryTest` leest dit bestand als bronlaag, exporteert het opnieuw
en vergelijkt formaat en geometrie. Zo wordt de aansluiting op het TAM-formaat
bij elke testronde gecontroleerd, ook zonder kopie van de hele repository.
Met de omgevingsvariabele `TAM_REPOSITORY` vergelijkt de test daarnaast vier
provinciebestanden uit een lokale kopie.
