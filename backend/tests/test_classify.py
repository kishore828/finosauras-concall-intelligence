"""Announcement classification rules."""

from app.ingest.classify import classify_announcement


def test_transcript_headline():
    c = classify_announcement("Transcript of the Earnings Call held on October 23, 2026")
    assert c.is_transcript and c.actionable


def test_transcript_subcategory_bse():
    c = classify_announcement(
        "Earnings Call Transcript - Q2 FY27",
        subcategory="Announcement under Regulation 30 (LODR)-Earnings Call Transcript",
    )
    assert c.is_transcript and c.quarter_hint == "Q2 FY27"


def test_call_intimation_is_not_transcript():
    c = classify_announcement(
        "Intimation of Earnings Conference Call scheduled on October 23, 2026"
    )
    assert not c.is_transcript


def test_audio_recording():
    c = classify_announcement("Audio recording of the analyst call held on October 15, 2026")
    assert c.is_audio_only and c.actionable


def test_unrelated_announcement():
    c = classify_announcement(
        "Loss of share certificate", subcategory="Reg. 39 (3) - Details of Loss of Certificate"
    )
    assert not c.actionable


def test_newspaper_publication_negative():
    c = classify_announcement("Newspaper publication of financial results Q2 FY27")
    assert not c.actionable


def test_transcript_beats_negative():
    c = classify_announcement(
        "Analyst institutional investor meet presentation - Earnings Call Transcript Q2 FY27"
    )
    assert c.is_transcript
