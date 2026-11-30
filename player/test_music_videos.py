import pytest

import player_state
import video_api
from music_videos import candidate_score, search_queries, valid_id


def video(title, channel, **extra):
    return dict(dict(id="abcdefghijk", title=title, channel=channel, duration=238,
                     channel_is_verified=True, age_limit=0, playable_in_embed=True), **extra)


@pytest.mark.parametrize("artist,title,channel,mv", [
    ("BTS", "Dynamite", "HYBE LABELS", "BTS (방탄소년단) 'Dynamite' Official MV"),
    ("The Killers", "Mr. Brightside", "TheKillersVEVO", "The Killers - Mr. Brightside (Official Music Video)"),
    ("Paramore", "Hard Times", "Paramore", "Paramore: Hard Times [OFFICIAL VIDEO]"),
])
def test_official_video(artist, title, channel, mv):
    track = dict(artist=artist, title=title, duration=215)
    assert candidate_score(track, video(mv, channel), detailed=True) > 0
    for wrong in (video(title + " (Official Lyric Video)", channel),
                  video(mv + " Making Film", channel), video(mv + " M/V Copy", channel),
                  video(title, artist),
                  video(mv, artist + " - Topic"), video(mv, "Verified Fan"),
                  video(mv, artist, channel_is_verified=False),
                  video(mv, channel, playable_in_embed=False), video(mv, channel, age_limit=18)):
        assert candidate_score(track, wrong, detailed=True) == 0


def test_channel_of_any_credited_artist():
    track = dict(artist="K/DA, League of Legends, i-dle, Mimi Webb", title="FIRESTARTER", duration=187)
    mv = "K/DA - FIRESTARTER (Official Music Video) | League of Legends"
    assert candidate_score(track, video(mv, "League of Legends", duration=190), detailed=True) > 0
    assert candidate_score(track, video(mv, "League of Legends", duration=190)) > 0
    assert candidate_score(track, video(mv, "League of Legends", duration=190, channel_is_verified=None), detailed=True) > 0
    assert candidate_score(track, video(mv, "Verified Fan", duration=190, channel_is_verified=None), detailed=True) == 0
    assert candidate_score(dict(artist="BTS", title="Dynamite", duration=215),
                           video("BTS 'Dynamite' Official MV", "HYBE LABELS", channel_is_verified=None), detailed=True) > 0
    assert candidate_score(dict(artist="BTS", title="Dynamite", duration=215),
                           video("BTS 'Dynamite' Official MV", "HYBE LABELS Fans", channel_is_verified=None), detailed=True) == 0
    assert candidate_score(track, video("FIRESTARTER - K/DA (Official Music Video)", "K/DA", duration=190), detailed=True) > 0
    for wrong in (video(mv, "League of Legends Fans", duration=190), video(mv, "Verified Fan", duration=190),
                  video(mv, "League of Legends - Topic", duration=190),
                  video(mv, "League of Legends", duration=190, channel_is_verified=False),
                  video("K/DA - FIRESTARTER (Lyric Video) | League of Legends", "League of Legends", duration=190)):
        assert candidate_score(track, wrong, detailed=True) == 0
    solo = dict(artist="K/DA", title="FIRESTARTER", duration=187)
    assert candidate_score(solo, video(mv, "League of Legends", duration=190), detailed=True) == 0
    comma = dict(artist="Tyler, The Creator", title="EARFQUAKE", duration=190)
    assert candidate_score(comma, video("Tyler, The Creator - EARFQUAKE (Official Music Video)", "Tyler, The Creator", duration=190), detailed=True) > 0
    assert search_queries(track)[0] == "K/DA FIRESTARTER official music video"


def test_label_channel_solo_with_feature():
    track = dict(artist="CHAEYOUNG", title="Avocado (Featuring Gliiico)", duration=141)
    jyp = "JYP Entertainment"
    for good in ('Welcome to LIL FANTASY CHAEYOUNG \u201cAVOCADO(feat.Gliiico)\u201d',
                 'CHAEYOUNG \u201cAVOCADO (feat. Gliiico)\u201d M/V', 'CHAEYOUNG "Avocado (Feat. Gliiico)" MV'):
        assert candidate_score(track, video(good, jyp, duration=190), detailed=True) > 0
        assert candidate_score(track, video(good, jyp, duration=190)) > 0
    base = 'CHAEYOUNG \u201cAVOCADO (feat. Gliiico)\u201d'
    for wrong in (video(base + " M/V", "Verified Fan", duration=190),
                  video(base + " M/V", jyp, duration=190, channel_is_verified=False),
                  video(base + " MV Behind", jyp, duration=190),
                  video(base + " M/V Commentary", jyp, duration=190),
                  video(base + " Official Audio", jyp, duration=190),
                  video(base + " Live Clip", jyp, duration=190),
                  video(base + " (Lyrics)", jyp, duration=190),
                  video("CHAEYOUNG \u201cSHOOT (Firecracker)\u201d M/V", jyp, duration=190)):
        assert candidate_score(track, wrong, detailed=True) == 0
    assert search_queries(track) == ["CHAEYOUNG Avocado official music video", "CHAEYOUNG Avocado M/V", "CHAEYOUNG Avocado MV"]


def test_live_and_tv_versions_never_win():
    track = dict(artist="TWICE", title="The Feels", duration=198)
    jyp = "JYP Entertainment"
    official = video('TWICE "The Feels" M/V', jyp, duration=198)
    assert candidate_score(track, official, detailed=True) > 0
    for bad in ('TWICE "The Feels" @ Music Bank', 'TWICE "The Feels" Inkigayo 2021', 'TWICE "The Feels" M COUNTDOWN',
                'TWICE "The Feels" Show! Music Core', 'TWICE "The Feels" Stage Mix', 'TWICE "The Feels" Performance',
                'TWICE "The Feels" Concert', 'TWICE "The Feels" Choreography Video', 'TWICE "The Feels" Relay Dance',
                'TWICE "The Feels" Special Video', 'TWICE "The Feels" Japan ver. Live', 'TWICE "The Feels" M/V (Performance ver.)',
                'TWICE "The Feels" Show Champion', 'TWICE "The Feels" Dance Video'):
        for channel in (jyp, "TWICE"):
            assert candidate_score(track, video(bad, channel, duration=198), detailed=True) == 0, bad
            assert candidate_score(track, video(bad, channel, duration=198)) == 0, bad
    spanish = dict(artist="Gloria Trevi", title="Todos Me Miran", duration=200)
    assert candidate_score(spanish, video("Gloria Trevi - Todos Me Miran (En Vivo Desde La Arena)", "Gloria Trevi", duration=200), detailed=True) == 0


def test_artist_channel_variants_and_japanese_quotes():
    track = dict(artist="TWICE", title="Candy Pop", duration=202)
    mv = "TWICE\u300eCandy Pop\u300fMusic Video"
    for channel in ("TWICE JAPAN OFFICIAL YouTube Channel", "TWICE JAPAN", "TWICE Official", "TWICE_official"):
        assert candidate_score(track, video(mv, channel, duration=265), detailed=True) > 0, channel
    assert candidate_score(track, video("TWICE\u300cCandy Pop\u300dMusic Video", "Warner Music Japan", duration=265), detailed=True) > 0
    for channel in ("TWICE Fans Japan", "KPOP EVOLUTION", "TWICE JAPAN OFFICIAL Fan", "Not TWICE Official"):
        assert candidate_score(track, video(mv, channel, duration=265), detailed=True) == 0, channel
    assert candidate_score(track, video("TWICE\u300cCandy Pop\u300dDance Practice ver.", "TWICE JAPAN OFFICIAL YouTube Channel", duration=199), detailed=True) == 0


def test_soundtrack_suffix_and_starship():
    track = dict(artist="BLACKPINK", title="THE GIRLS - BLACKPINK THE GAME OST", duration=162)
    assert search_queries(track)[0] == "BLACKPINK THE GIRLS official music video"
    assert candidate_score(track, video("BLACKPINK THE GAME - \u2018THE GIRLS\u2019 MV", "BLACKPINK", duration=164), detailed=True) > 0
    assert candidate_score(track, video("BLACKPINK - 'THE GIRLS' M/V TEASER", "BLACKPINK", duration=164), detailed=True) == 0
    ive = dict(artist="IVE", title="After LIKE", duration=177)
    assert candidate_score(ive, video("IVE 'After LIKE' MV", "STARSHIP", duration=181), detailed=True) > 0


def test_query_and_ids():
    assert search_queries(dict(artist="Queen feat. Guest", title="One Vision (2011 Remastered)"))[0] == "Queen One Vision official music video"
    assert valid_id("A_z-0123456")
    for bad in ("abcdefghijk\n", "abcdefghij?", "https://youtu.be/abcdefghijk", None):
        assert not valid_id(bad)


def test_video_routes(monkeypatch):
    from fastapi.testclient import TestClient
    import music_videos
    import server

    monkeypatch.setattr(music_videos, "AVAILABLE", True)
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "test-video", "music_videos": True})
    with player_state._db_lock, player_state.db:
        cursor = player_state.db.execute(
            "INSERT INTO tracks(path, artist, title, duration) VALUES (?, ?, ?, ?)",
            ("/video-test-song", "BTS; Halsey", "Dynamite", 215),
        )
    tid = cursor.lastrowid
    calls = []
    videos = [{"id": "gdZLi9oWNZg", "title": "Dynamite", "channel": "HYBE LABELS"}]
    monkeypatch.setattr(music_videos, "resolve", lambda track: calls.append(track) or videos)
    desktop = TestClient(server.app, base_url="http://127.0.0.1:47661")
    mobile = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    local_url = f"/api/videos/{tid}"
    remote_url = f"/api/l/videos/{tid}"
    try:
        assert mobile.get(remote_url).status_code == 403
        assert desktop.get(local_url, headers={"Origin": "https://example.com"}).status_code == 403
        assert desktop.get(local_url).json() == {"videos": videos, "selected": None}
        assert desktop.put(local_url, json={"id": "abcdefghijk"}).status_code == 400
        assert mobile.put(remote_url, params={"k": "test-video"}, json={"id": videos[0]["id"]}).status_code == 200
        assert desktop.get(local_url).json()["selected"] == videos[0]["id"]
        assert len(calls) == 1
        assert calls[0]["artist"] == "BTS, Halsey"
        with player_state._db_lock, player_state.db:
            player_state.db.execute("UPDATE music_video_cache SET expires=0 WHERE path=?", ("/video-test-song",))
        with video_api._video_search:
            assert desktop.get(local_url).status_code == 429
        assert desktop.get(local_url).json()["selected"] == videos[0]["id"]
        assert len(calls) == 2
        monkeypatch.setattr(music_videos, "AVAILABLE", False)
        assert desktop.get(local_url).status_code == 404
    finally:
        with player_state._db_lock, player_state.db:
            player_state.db.execute("DELETE FROM tracks WHERE id=?", (tid,))
            player_state.db.execute("DELETE FROM music_video_cache WHERE path=?", ("/video-test-song",))


def test_official_api_resolver(monkeypatch):
    import music_videos

    def api(resource, key, **params):
        assert key == "test-key"
        if resource == "search":
            assert params["videoEmbeddable"] == "true"
            return [{"id": {"videoId": "abcdefghijk"}}]
        assert resource == "videos" and params["id"] == "abcdefghijk"
        return [{"id": "abcdefghijk", "snippet": {
            "title": "Paper Pines - Clockwork Rain (Official Music Video)",
            "channelTitle": "Paper Pines", "liveBroadcastContent": "none",
        }, "contentDetails": {"duration": "PT3M58S"}, "status": {
            "embeddable": True, "privacyStatus": "public",
        }}]

    monkeypatch.setenv("AF_VIDEO_API_KEY", "test-key")
    monkeypatch.setattr(music_videos, "_video_api", api)
    assert music_videos.resolve(dict(artist="Paper Pines", title="Clockwork Rain", duration=238)) == [
        {"id": "abcdefghijk", "title": "Paper Pines - Clockwork Rain (Official Music Video)", "channel": "Paper Pines"},
    ]
