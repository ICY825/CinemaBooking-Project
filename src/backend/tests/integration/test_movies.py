"""Danh mục phim và thể loại (PRD F2.1, task 2.1)."""

from __future__ import annotations

from datetime import timedelta

from app.common.enums import UserRole
from app.models import AuditLog, Movie
from app.modules.movies.service import local_today
from tests.integration import factories as f


API = "/api/v1"


def _create_genre(client, headers, name):
    res = client.post(f"{API}/genres", json={"name": name}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_genre_crud_and_case_insensitive_duplicate(client, admin_headers):
    genre_id = _create_genre(client, admin_headers, "Hành động")
    res = client.post(f"{API}/genres", json={"name": "  hành ĐỘNG "}, headers=admin_headers)
    assert res.status_code == 409
    assert res.json()["error"] == {
        "code": "DUPLICATE_RESOURCE",
        "message": "Thể loại đã tồn tại.",
        "details": {"field": "name"},
    }

    res = client.patch(
        f"{API}/genres/{genre_id}", json={"name": "Hành Động"}, headers=admin_headers
    )
    assert res.status_code == 200
    assert client.get(f"{API}/genres").json() == [{"id": genre_id, "name": "Hành Động"}]

    assert client.delete(f"{API}/genres/{genre_id}", headers=admin_headers).status_code == 204
    assert client.get(f"{API}/genres").json() == []
    assert client.delete(f"{API}/genres/{genre_id}", headers=admin_headers).status_code == 404


def test_only_catalog_manager_can_write(client, make_user, login, cinema):
    for user in (make_user(UserRole.CUSTOMER), make_user(UserRole.STAFF, cinema_id=cinema.id)):
        headers = login(user)
        res = client.post(
            f"{API}/movies", json={"title": "X", "duration_minutes": 90}, headers=headers
        )
        assert res.status_code == 403
        assert (
            client.post(f"{API}/genres", json={"name": "Hài"}, headers=headers).status_code == 403
        )
    assert (
        client.post(f"{API}/movies", json={"title": "X", "duration_minutes": 90}).status_code == 401
    )


def test_create_movie_with_genres_and_audit(client, db, admin_headers):
    drama = _create_genre(client, admin_headers, "Tâm lý")
    romance = _create_genre(client, admin_headers, "Tình cảm")
    body = {
        "title": "  Mai  ",
        "description": "Phim của Trấn Thành",
        "duration_minutes": 131,
        "age_rating": "T18",
        "rating": 8.5,
        "director": "Trấn Thành",
        "release_date": str(local_today() - timedelta(days=3)),
        "poster_url": "https://example.com/mai.jpg",
        "genre_ids": [romance, drama, drama],
    }
    res = client.post(f"{API}/movies", json=body, headers=admin_headers)
    assert res.status_code == 201, res.text
    movie = res.json()
    assert movie["title"] == "Mai"
    assert movie["rating"] == 8.5
    assert movie["status"] == "now_showing"
    assert movie["row_version"] == 1
    assert [g["name"] for g in movie["genres"]] == ["Tâm lý", "Tình cảm"]

    assert client.get(f"{API}/movies/{movie['id']}").json() == movie
    log = db.query(AuditLog).filter_by(action="movie.create").one()
    assert sorted(log.after["genre_ids"]) == sorted([drama, romance])


def test_create_movie_validation(client, admin_headers):
    base = {"title": "Phim", "duration_minutes": 100}
    bad_bodies = [
        {**base, "duration_minutes": 0},
        {**base, "rating": 10.5},
        {**base, "age_rating": "T21"},
        {**base, "poster_url": "javascript:alert(1)"},
        {**base, "release_date": "2026-12-10", "end_date": "2026-12-01"},
    ]
    for body in bad_bodies:
        res = client.post(f"{API}/movies", json=body, headers=admin_headers)
        assert res.status_code == 422, body
        assert res.json()["error"]["code"] == "VALIDATION_ERROR"

    res = client.post(f"{API}/movies", json={**base, "genre_ids": [999]}, headers=admin_headers)
    assert res.status_code == 422
    assert res.json()["error"]["details"][0]["location"] == ["body", "genre_ids"]


def test_list_movies_filters_sort_and_pagination(client, db, admin_headers):
    today = local_today()
    action = _create_genre(client, admin_headers, "Hành động")
    f.make_movie(db, "Đang chiếu A", release_date=today - timedelta(days=10), director="Nolan")
    f.make_movie(
        db, "Đã hết", release_date=today - timedelta(days=60), end_date=today - timedelta(days=1)
    )
    f.make_movie(db, "Sắp chiếu", release_date=today + timedelta(days=7), age_rating="T16")
    f.make_movie(db, "Chưa có lịch")
    showing = f.make_movie(db, "Đang chiếu B_%", release_date=today)
    client.patch(
        f"{API}/movies/{showing.id}",
        json={"genre_ids": [action], "row_version": 1},
        headers=admin_headers,
    )

    def titles(**params):
        res = client.get(f"{API}/movies", params=params)
        assert res.status_code == 200, res.text
        return [m["title"] for m in res.json()["items"]]

    assert titles(status="now_showing", sort="title") == ["Đang chiếu A", "Đang chiếu B_%"]
    assert titles(status="coming_soon", sort="title") == ["Chưa có lịch", "Sắp chiếu"]
    assert titles(status="ended") == ["Đã hết"]
    assert titles(genre_id=action) == ["Đang chiếu B_%"]
    assert titles(age_rating="T16") == ["Sắp chiếu"]
    assert titles(q="nolan") == ["Đang chiếu A"]
    # Ký tự đại diện của LIKE trong từ khoá được so khớp nguyên văn.
    assert titles(q="b_%") == ["Đang chiếu B_%"]
    assert titles(q="_") == ["Đang chiếu B_%"]

    page = client.get(f"{API}/movies", params={"page_size": 2, "page": 2, "sort": "title"}).json()
    assert page["total"] == 5
    # Thứ tự chữ có dấu khác nhau giữa SQLite (nhị phân) và MySQL (utf8mb4_0900_ai_ci), nhưng
    # trang 2 trùng nhau trên cả hai.
    assert [m["title"] for m in page["items"]] == ["Đang chiếu A", "Đang chiếu B_%"]

    assert client.get(f"{API}/movies", params={"sort": "price"}).status_code == 422


def test_update_movie_partial_and_version_conflict(client, db, admin_headers):
    movie = f.make_movie(db, "Dune", rating=8, director="Villeneuve")
    url = f"{API}/movies/{movie.id}"

    res = client.patch(
        url,
        json={"title": None, "director": None, "duration_minutes": 166, "row_version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    # `null` cho cột bắt buộc bị bỏ qua, cho cột cho phép null thì xoá giá trị.
    assert (data["title"], data["director"], data["duration_minutes"]) == ("Dune", None, 166)
    assert data["row_version"] == 2

    res = client.patch(url, json={"title": "Dune 2", "row_version": 1}, headers=admin_headers)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "VERSION_CONFLICT"

    res = client.patch(
        url, json={"end_date": "2020-01-01", "row_version": 2}, headers=admin_headers
    )
    # Phim chưa có ngày khởi chiếu: end_date nào cũng hợp lệ, và đã qua thì là "ended".
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "ended"


def test_update_rejects_end_before_existing_release(client, db, admin_headers):
    movie = f.make_movie(db, "Kung Fu Panda", release_date=local_today())
    res = client.patch(
        f"{API}/movies/{movie.id}",
        json={"end_date": str(local_today() - timedelta(days=1)), "row_version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 422
    assert res.json()["error"]["details"][0]["location"] == ["body", "end_date"]


def test_delete_movie_is_soft_and_blocked_by_upcoming_showtime(client, db, admin_headers, cinema):
    movie = f.make_movie(db, "Có suất")
    room = f.make_auditorium(db, cinema)
    showtime = f.make_showtime(db, movie, room)

    res = client.delete(f"{API}/movies/{movie.id}", headers=admin_headers)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "INVALID_STATE"

    # Suất đã chiếu xong không chặn việc xoá phim.
    showtime.starts_at -= timedelta(days=3)
    showtime.ends_at -= timedelta(days=3)
    db.commit()
    assert client.delete(f"{API}/movies/{movie.id}", headers=admin_headers).status_code == 204

    assert client.get(f"{API}/movies/{movie.id}").status_code == 404
    assert client.get(f"{API}/movies").json()["total"] == 0
    db.expire_all()
    assert db.get(Movie, movie.id).deleted_at is not None  # vẫn còn cho vé/báo cáo cũ
