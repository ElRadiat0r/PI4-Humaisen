from django.test import SimpleTestCase

from consultations.models import ALLOWED_TRANSITIONS, Consultation, InvalidTransition, Status

VALID = [
    (Status.SCHEDULED, Status.IN_PROGRESS),
    (Status.IN_PROGRESS, Status.INTERRUPTED),
    (Status.INTERRUPTED, Status.IN_PROGRESS),
    (Status.IN_PROGRESS, Status.ENDED),
    (Status.INTERRUPTED, Status.ENDED),
    (Status.ENDED, Status.CLOSED_NO_RECORDING),
    (Status.ENDED, Status.TRANSCRIBING),
    (Status.TRANSCRIBING, Status.TRANSCRIBED),
    (Status.TRANSCRIBING, Status.TRANSCRIPTION_FAILED),
    (Status.TRANSCRIPTION_FAILED, Status.TRANSCRIBING),
    (Status.TRANSCRIBED, Status.TRANSCRIBING),
    # consentement retiré après l'appel : enregistrements effacés, consultation close
    (Status.TRANSCRIBING, Status.CLOSED_NO_RECORDING),
    (Status.TRANSCRIBED, Status.CLOSED_NO_RECORDING),
    (Status.TRANSCRIPTION_FAILED, Status.CLOSED_NO_RECORDING),
]


class TransitionTests(SimpleTestCase):
    def test_valid_transitions(self):
        for current, target in VALID:
            with self.subTest(f"{current} → {target}"):
                c = Consultation(status=current)
                c.transition_to(target)
                self.assertEqual(c.status, target)

    def test_every_other_transition_is_refused(self):
        valid = set(VALID)
        for current in Status:
            for target in Status:
                if (current, target) in valid:
                    continue
                with self.subTest(f"{current} → {target}"):
                    with self.assertRaises(InvalidTransition):
                        Consultation(status=current).transition_to(target)

    def test_table_and_list_agree(self):
        table = {(a, b) for a, targets in ALLOWED_TRANSITIONS.items() for b in targets}
        self.assertEqual(table, set(VALID))

    def test_closed_no_recording_is_final(self):
        self.assertEqual(ALLOWED_TRANSITIONS[Status.CLOSED_NO_RECORDING], set())
