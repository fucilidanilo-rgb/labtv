import json
import unittest
from datetime import date
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from main import DAILY_GENRE, OLLAMA, OLLAMA_EMBED, TMDB, app, requested_count, person_queries


class CinemaChatTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.tmdb_movies = [{"id": 10, "title": "Film dal catalogo", "overview": "Trama verificata",
                             "release_date": date.today().isoformat()}]

    def send(self, body, ollama_ids=None, *, tmdb_status=200, routes=None, embeddings=None):
        self.tmdb_paths = []

        def respond(request):
            if str(request.url) == OLLAMA_EMBED:
                if embeddings is None:
                    return httpx.Response(503)
                self.embedding_input = json.loads(request.content)["input"]
                return httpx.Response(200, json={"embeddings": embeddings})
            if str(request.url).startswith(DAILY_GENRE):
                self.tmdb_request = request
                return httpx.Response(tmdb_status, json=(routes or {})[request.url.params["id"]])
            if str(request.url).startswith(TMDB):
                self.tmdb_request = request
                path = request.url.path.removeprefix("/tmdb")
                self.tmdb_paths.append(path)
                payload = (routes or {}).get(path, {"results": self.tmdb_movies})
                return httpx.Response(tmdb_status, json=payload)
            self.assertEqual(str(request.url), OLLAMA)
            if ollama_ids is None:
                raise httpx.ConnectError("Ollama spento", request=request)
            prompt = json.loads(json.loads(request.content)["messages"][1]["content"])
            slots = {title: slot for slot, title, *_ in prompt["film"]}
            rows = self.tmdb_movies + [movie for payload in (routes or {}).values()
                                      for movie in payload.get("results", [])]
            by_id = {row["id"]: slots.get(row["title"], 999) for row in rows if "title" in row}
            content = json.dumps({"scelte": [by_id.get(movie_id, 999) for movie_id in ollama_ids]})
            return httpx.Response(200, json={"message": {"content": content}})

        async_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("main.httpx.AsyncClient", return_value=async_client):
            return self.client.post("/cinema/chat", json=body)

    def test_model_ids_are_intersected_with_tmdb_and_deduplicated(self):
        self.tmdb_movies[0]["genre_ids"] = [878]
        response = self.send({"message": "Cerco fantascienza", "genres": ["Azione"]}, [999, 10, 10])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "ai")
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [10])
        self.assertEqual(self.tmdb_request.url.params["with_genres"], "878")

    def test_unavailable_ollama_uses_tmdb_and_preserves_context(self):
        self.tmdb_movies[0].update(release_date="1995-01-01", original_language="it", genre_ids=[35])
        response = self.send({"message": "Qualcosa sotto 100 minuti", "context": ["Commedia italiana anni '90"]})
        self.assertEqual(response.json()["mode"], "catalog")
        self.assertEqual(response.json()["movies"][0]["id"], 10)
        self.assertEqual(self.tmdb_request.url.params["with_genres"], "35")
        self.assertEqual(self.tmdb_request.url.params["with_runtime.lte"], "100")
        self.assertEqual(self.tmdb_request.url.params["primary_release_date.gte"], "1990-01-01")
        self.assertEqual(self.tmdb_request.url.params["with_original_language"], "it")

    def test_unknown_ids_trigger_catalog_fallback(self):
        response = self.send({"message": "Cerco un film"}, [999])
        self.assertEqual(response.json()["mode"], "catalog")
        self.assertEqual(response.json()["movies"][0]["id"], 10)

    def test_similar_title_sources_genres_and_model_ranking(self):
        reference = {"id": 11324, "title": "Shutter Island", "genre_ids": [53, 9648]}
        aligned = {"id": 21, "title": "Un mistero", "genre_ids": [53, 9648],
                   "overview": "Un detective indaga in un ospedale psichiatrico.", "release_date": "1999-01-01"}
        second = {"id": 22, "title": "La memoria", "genre_ids": [53],
                  "overview": "Un uomo perde la memoria.", "release_date": "1970-01-01"}
        horror = {"id": 23, "title": "Sopravvivenza", "genre_ids": [53, 27],
                  "overview": "Una lotta per la sopravvivenza.", "release_date": "2020-01-01"}
        response = self.send(
            {"message": "Tre thriller psicologici come Shutter Island, per favore"}, [23, 22, 21],
            routes={"/search/movie": {"results": [reference]},
                    "/movie/11324/recommendations": {"results": [reference, aligned, horror]},
                    "/movie/11324/similar": {"results": [second, horror]},
                    "/movie/11324/keywords": {"keywords": [{"id": 123, "name": "amnesia"}]},
                    "/discover/movie": {"results": [second]}},
        )
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(self.tmdb_paths, ["/search/movie", "/movie/11324/recommendations",
                                               "/movie/11324/similar", "/movie/11324/keywords",
                                               *(["/discover/movie"] * 3)])
        self.assertEqual(response.json()["mode"], "ai")
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [22, 21])
        self.assertIn("identità e memoria", response.json()["movies"][0]["reason"])
        self.assertEqual(self.tmdb_request.url.params["with_genres"], "53")
        self.assertEqual(self.tmdb_request.url.params["sort_by"], "vote_average.desc")
        self.assertEqual(self.tmdb_request.url.params["primary_release_date.lte"],
                         f"{date.today().year - 3}-12-31")

    def test_recent_sorting_is_opt_in(self):
        self.send({"message": "Consigliami thriller recenti"})
        self.assertEqual(self.tmdb_request.url.params["sort_by"], "primary_release_date.desc")
        self.assertIn("primary_release_date.gte", self.tmdb_request.url.params)

    def test_quick_genre_uses_daily_selection_without_ollama(self):
        rows = [
            {"id": number, "title": f"Film {number}", "overview": "Trama", "genre_ids": [genre],
             "release_date": date.today().isoformat()}
            for number, genre in [(1, 53), (2, 53), (3, 53), (4, 35), (5, 35), (6, 35)]
        ]
        routes = {"53": {"movies": rows[:3]}, "35": {"movies": rows[3:]}}
        thriller = {"message": "Consigliami tre film.", "quick_genre": "Thriller"}
        comedy = {"message": "Consigliami tre film.", "quick_genre": "Commedia"}
        first = self.send(thriller, routes=routes)
        self.assertEqual([row["id"] for row in first.json()["movies"]], [1, 2, 3])
        self.assertEqual(self.tmdb_request.url.params["id"], "53")
        self.assertEqual(first.json()["mode"], "catalog")
        second = self.send(comedy, routes=routes)
        self.assertEqual([row["id"] for row in second.json()["movies"]], [4, 5, 6])
        self.assertEqual(self.tmdb_request.url.params["id"], "35")
        self.assertEqual(self.send(thriller, routes=routes, tmdb_status=502).status_code, 503)
        self.assertEqual(self.tmdb_paths, [])

    def test_explicit_year_and_future_exclusion(self):
        rows = [
            {"id": number, "title": f"Film {number}", "overview": "Trama", "genre_ids": [53],
             "release_date": released}
            for number, released in [(1, "2018-01-01"), (2, "2019-01-01"), (3, "2099-01-01")]
        ]
        response = self.send({"message": "Thriller del 2018"}, [1, 2, 3],
                             routes={"/discover/movie": {"results": rows}})
        self.assertEqual([row["id"] for row in response.json()["movies"]], [1])
        self.assertEqual(self.tmdb_paths, ["/discover/movie"])
        self.assertEqual(self.tmdb_request.url.params["primary_release_date.gte"], "2018-01-01")

    def test_christmas_with_and_without_genre_uses_verified_keyword(self):
        movie = {**self.tmdb_movies[0], "genre_ids": [35]}
        routes = {"/search/keyword": {"results": [{"id": 44, "name": "christmas"}]},
                  "/discover/movie": {"results": [movie]}}
        for message, genre in [("Natale", None), ("Commedie natalizie", "35")]:
            with self.subTest(message=message):
                response = self.send({"message": message, "genres": ["Thriller"],
                                      "context": ["Film del 2018"]}, [10], routes=routes)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["mode"], "ai")
                self.assertIn("Natale", response.json()["movies"][0]["reason"])
                self.assertEqual(self.tmdb_request.url.params["with_keywords"], "44")
                self.assertEqual(self.tmdb_request.url.params.get("with_genres"), genre)

    def test_director_search_requires_director_credit_not_just_crew(self):
        actual = {**self.tmdb_movies[0], "genre_ids": [53]}
        producer = {**actual, "id": 88, "title": "Solo produzione"}
        routes = {
            "/search/person": {"results": [{"id": 42, "name": "Nome Cognome"}]},
            "/person/42/movie_credits": {"cast": [], "crew": [
                {"id": 10, "job": "Director"}, {"id": 88, "job": "Producer"}
            ]},
            "/discover/movie": {"results": [producer, actual]},
        }
        response = self.send({"message": "Film diretti da nome cognome"}, [88, 10], routes=routes)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [10])
        self.assertEqual(self.tmdb_request.url.params["with_crew"], "42")
        self.assertIn("alla regia", response.json()["movies"][0]["reason"])

    def test_actor_name_particle_and_cast_credit_are_preserved(self):
        routes = {
            "/search/person": {"results": [{"id": 50, "name": "Nome de Cognome"}]},
            "/person/50/movie_credits": {"cast": [{"id": 10}], "crew": []},
        }
        response = self.send({"message": "Film con Nome de Cognome"}, [10], routes=routes)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "ai")
        self.assertEqual(self.tmdb_request.url.params["with_cast"], "50")
        self.assertIn("nel cast", response.json()["movies"][0]["reason"])

    def test_combines_genres_and_excludes_negated_genre(self):
        base = {**self.tmdb_movies[0], "overview": "La vigilia di Natale fa incontrare due sconosciuti."}
        rows = [
            {**base, "id": 10, "genre_ids": [35, 10749]},
            {**base, "id": 11, "title": "Commedia senza storia d'amore", "genre_ids": [35]},
            {**base, "id": 12, "title": "Natale horror", "genre_ids": [35, 10749, 27]},
        ]
        routes = {"/search/keyword": {"results": [{"id": 44, "name": "christmas"}]},
                  "/discover/movie": {"results": rows}}
        response = self.send({"message": "Commedie romantiche di Natale senza horror"}, [11, 12, 10], routes=routes)
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [10])
        self.assertEqual(self.tmdb_request.url.params["with_genres"], "35,10749")
        self.assertIn(base["overview"], response.json()["movies"][0]["reason"])

    def test_local_semantic_pass_can_promote_a_plot_beyond_initial_top_six(self):
        rows = [{**self.tmdb_movies[0], "id": index, "title": f"Film {index}",
                 "overview": f"Una sinossi distinta per il film {index}.", "vote_average": 10 - index / 10}
                for index in range(1, 9)]
        vectors = [[1, 0], *([[0, 1]] * 7), [1, 0]]
        response = self.send({"message": "Cerco un film"}, [8, 2, 1],
                             routes={"/discover/movie": {"results": rows}}, embeddings=vectors)
        self.assertEqual(response.json()["mode"], "ai")
        self.assertEqual(response.json()["movies"][0]["id"], 8)
        self.assertIn("Una sinossi distinta per il film 8", self.embedding_input[-1])

    def test_natural_quantities_do_not_consume_dates_or_duration(self):
        for text, count in [
            ("Mi suggerisci due film?", 2),
            ("Indicami 5 ottimi thriller del 2024", 5),
            ("Puoi consigliarmi cinque?", 5),
            ("Me ne dai altri due?", 2),
            ("una decina di film", 10),
            ("ventitré titoli", 23),
            ("Film del 1998 sotto 100 minuti", 3),
            ("Film degli anni 90", 3),
            ("2024", 3),
        ]:
            with self.subTest(text=text):
                self.assertEqual(requested_count(text), count)

    def test_genre_phrase_is_not_mistaken_for_person_and_stale_filters_are_ignored(self):
        message = "Quattro film di animazione oppure commedie del 2024"
        self.assertEqual(person_queries(message), [])
        movies = [
            {**self.tmdb_movies[0], "id": 1, "title": "Animazione", "genre_ids": [16], "release_date": "2024-02-01"},
            {**self.tmdb_movies[0], "id": 2, "title": "Commedia", "genre_ids": [35], "release_date": "2024-03-01"},
            {**self.tmdb_movies[0], "id": 3, "title": "Horror", "genre_ids": [27], "release_date": "2024-03-01"},
        ]
        response = self.send({"message": message, "genres": ["Horror"], "context": ["Horror del 2001"]}, [1, 2, 3],
                             routes={"/discover/movie": {"results": movies}})
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [1, 2])
        self.assertEqual(self.tmdb_paths, ["/discover/movie"])

    def test_natural_combination_keeps_dates_after_exclusion(self):
        self.tmdb_movies[0].update(genre_ids=[878], release_date="2014-01-01")
        routes = {"/search/keyword": {"results": [{"id": 55, "name": "space travel"}]}}
        response = self.send({"message": "Cinque film di fantascienza nello spazio senza azione tra il 1968 e il 2019"},
                             [10], routes=routes)
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [10])
        self.assertEqual(self.tmdb_request.url.params["primary_release_date.gte"], "1968-01-01")
        self.assertEqual(self.tmdb_request.url.params["primary_release_date.lte"], "2019-12-31")

    def test_similar_reference_preserves_its_central_plot_motif(self):
        reference = {"id": 101, "title": "Original Title - Titolo di riferimento", "genre_ids": [53],
                     "overview": "Un bambino crede di vedere la gente morta."}
        shared = {**self.tmdb_movies[0], "genre_ids": [53]}
        weak = {**shared, "id": 20, "title": "Mistero generico"}
        routes = {
            "/search/movie": {"results": [reference]},
            "/movie/101/recommendations": {"results": [weak, shared]},
            "/movie/101/similar": {"results": []},
            "/movie/101/keywords": {"keywords": [{"id": 77, "name": "ghost"}, {"id": 88, "name": "murder"}]},
            "/movie/10/keywords": {"keywords": [{"id": 77, "name": "ghost"}]},
            "/movie/20/keywords": {"keywords": [{"id": 88, "name": "murder"}]},
            "/discover/movie": {"results": []},
        }
        response = self.send({"message": 'Due thriller simili a "Titolo di riferimento"'}, [20, 10], routes=routes)
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [10])
        self.assertIn("un solo film pertinente", response.json()["message"])

    def test_flexible_counts_cap_and_shortage_in_both_modes(self):
        films = [{**self.tmdb_movies[0], "id": index, "title": f"Film {index}"} for index in range(1, 13)]
        for message, count in [("Due film", 2), ("5 film", 5), ("Consigli di cinema", 3), ("Venti film", 10)]:
            with self.subTest(message=message):
                response = self.send({"message": message}, list(range(1, 13)),
                                     routes={"/discover/movie": {"results": films}})
                reply = response.json()
                self.assertEqual(response.status_code, 200)
                self.assertEqual(reply["mode"], "ai")
                self.assertEqual(len({movie["id"] for movie in reply["movies"]}), count)
                if count == 10:
                    self.assertIn("massimo per richiesta è 10", reply["message"])
        for ids in ([1, 2], None):
            response = self.send({"message": "Cinque film"}, ids,
                                 routes={"/discover/movie": {"results": films[:2]}})
            self.assertEqual(len(response.json()["movies"]), 2)
            self.assertIn("solo 2 film pertinenti", response.json()["message"])

    def test_actor_director_theme_genre_and_period_are_intersected(self):
        movies = [{**self.tmdb_movies[0], "id": number, "title": f"Film {number}", "genre_ids": genres,
                   "release_date": released}
                  for number, genres, released in [(1, [35], "2024-01-01"), (2, [35], "2024-02-01"),
                                                   (3, [35], "2024-03-01"), (4, [27], "2024-04-01"),
                                                   (5, [35], "2023-01-01")]]
        routes = {
            "/search/person": {"results": [{"id": 41, "name": "Nome Regista"}, {"id": 42, "name": "Nome Attore"}]},
            "/person/41/movie_credits": {"cast": [], "crew": [
                {"id": movie_id, "job": "Director"} for movie_id in [1, 2, 4, 5]
            ]},
            "/person/42/movie_credits": {"cast": [{"id": movie_id} for movie_id in [1, 3, 4, 5]], "crew": []},
            "/search/keyword": {"results": [{"id": 44, "name": "christmas"}]},
            "/discover/movie": {"results": movies},
        }
        response = self.send({"message": "Cinque commedie natalizie dirette da Nome Regista con Nome Attore del 2024"},
                             [2, 3, 4, 5, 1], routes=routes)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([movie["id"] for movie in response.json()["movies"]], [1])
        self.assertIn("un solo film pertinente", response.json()["message"])
        params = self.tmdb_request.url.params
        self.assertEqual(params["with_cast"], "42")
        self.assertEqual(params["with_crew"], "41")
        self.assertEqual(params["with_genres"], "35")
        self.assertEqual(params["with_keywords"], "44")
        self.assertEqual(params["primary_release_date.gte"], "2024-01-01")

    def test_tmdb_outage_returns_controlled_error(self):
        response = self.send({"message": "Consigliami un film"}, tmdb_status=502)
        self.assertEqual(response.status_code, 503)

    def test_italian_greeting_and_input_validation(self):
        self.assertEqual(self.client.post("/cinema/chat", json={"message": "Ciao!"}).json()["mode"], "help")
        self.assertEqual(self.client.post("/cinema/chat", json={"message": "  "}).status_code, 422)
