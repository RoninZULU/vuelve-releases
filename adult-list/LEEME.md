# Lista de contenido adulto

La lista que usa Vuelve para ordenador para bloquear el contenido adulto. Se publica en la release
[`adult-list`](https://github.com/RoninZULU/vuelve-releases/releases/tag/adult-list) en dos
formas: `adult-domains.txt` (un dominio por línea) y `adult-domains.txt.gz` (la misma, comprimida).

Se regenera sola cada lunes (`.github/workflows/adult-list.yml`) juntando siete listas públicas,
sin las webs que no son porno (`nunca_bloquear.txt`) y exigiendo que varias coincidan en las webs
más visitadas. Las reglas, en la cabecera de `build_adult_list.py`; las fuentes y sus licencias,
en la cabecera de la propia lista. Las cifras de la última vez, en `estado.json`.

Esta recopilación se distribuye bajo GPL-3.0.

¿Bloquea una web que no es porno? Avísanos desde la app (clic derecho en la línea de la lista,
«Avisar de una web que no es porno») o escribe a hola@providencehq.es.
