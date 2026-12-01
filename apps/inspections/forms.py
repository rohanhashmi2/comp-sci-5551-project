from datetime import timedelta

from django import forms
from django.forms.models import BaseModelFormSet
from django.utils import timezone

from .models import DEADLINE_DAYS_BY_SEVERITY, Inspection, InspectionResult


class InspectionScheduleForm(forms.ModelForm):
    class Meta:
        model = Inspection
        fields = ("store", "scheduled_for")
        widgets = {
            "scheduled_for": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["store"].empty_label = "Choose a store…"

    def clean_scheduled_for(self):
        value = self.cleaned_data["scheduled_for"]
        if value <= timezone.now():
            raise forms.ValidationError(
                "The date must be in the future.", code="not_future"
            )
        return value


class ReinspectionScheduleForm(forms.ModelForm):
    """Date of a follow-up visit (Story 15).

    The store and the parent inspection come from the inspection being
    followed up, so the date is the only field. Shares the future-date
    rule with the original scheduling form.
    """

    class Meta:
        model = Inspection
        fields = ("scheduled_for",)
        labels = {"scheduled_for": "Re-inspection date"}
        widgets = {
            "scheduled_for": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }

    clean_scheduled_for = InspectionScheduleForm.clean_scheduled_for


class InspectionResultForm(forms.ModelForm):
    """One row of the conducting formset.

    Only ``outcome`` is editable in Story 6. Dev 2's Stories 7 and 8
    extend ``Meta.fields`` with ``comment`` and ``photo`` and add a
    per-form ``clean`` enforcing those-are-required-when-FAIL.
    """

    # Override the auto-generated field to drop the blank option. By
    # default ModelForm adds ("", "---------") to the choices of any
    # CharField(choices=...) without a default, which (a) muddies the
    # AC 6.1 "offers pass, fail, and not applicable" assertion and
    # (b) lets an empty POST validate as "chose blank" instead of
    # tripping required=True. We want the empty case to raise.
    outcome = forms.ChoiceField(
        choices=InspectionResult.Outcome.choices,
        widget=forms.RadioSelect,
        required=True,
    )

    comment = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4}),
        required=False,
    )

    photo = forms.ImageField(required=False)

    deadline = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}), required=False
    )

    severity = forms.ChoiceField(
        choices=[("", "—")] + InspectionResult.Severity.choices,
        required=False,
        widget=forms.Select,
    )

    corrected_on_site = forms.BooleanField(required=False)

    class Meta:
        model = InspectionResult
        fields = [
            "outcome",
            "comment",
            "photo",
            "deadline",
            "severity",
            "corrected_on_site",
        ]

    def clean(self):
        cleaned_data = super().clean()

        outcome = cleaned_data.get("outcome")
        severity = cleaned_data.get("severity")
        corrected_on_site = cleaned_data.get("corrected_on_site")
        comment = (cleaned_data.get("comment") or "").strip()
        photo = cleaned_data.get("photo")
        deadline = cleaned_data.get("deadline")

        if outcome == InspectionResult.Outcome.FAIL:

            if not severity:
                self.add_error(
                    "severity", "A severity is required when an item fails."
                )

            if not comment:
                self.add_error("comment", "A comment is required when an item fails.")

            if photo:
                if photo.size > (5 * 1024 * 1024):
                    self.add_error("photo", "A photo cannot be larger than 5MB.")

            if not photo:
                self.add_error("photo", "A photo is required when an item fails.")

            if corrected_on_site:
                # US-16: the violation was fixed during the visit, so
                # there is nothing outstanding to have a deadline for.
                # Discard any deadline the inspector supplied.
                cleaned_data["deadline"] = None
            else:
                if deadline and deadline <= timezone.localdate():
                    self.add_error(
                        "deadline", "Deadline must be scheduled in the future."
                    )
                elif not deadline and severity:
                    # US-19: derive the deadline from severity when the
                    # inspector did not supply one.
                    cleaned_data["deadline"] = timezone.localdate() + timedelta(
                        days=DEADLINE_DAYS_BY_SEVERITY[severity]
                    )

        return cleaned_data


class InspectionSubmitForm(forms.Form):
    """Closing notes required to submit a conducted inspection.

    Kept as a plain Form (not a ModelForm) because the "notes required"
    rule is specific to the submit step — the ``Inspection.notes`` model
    field itself remains ``blank=True`` so the field can stay empty while
    the inspection is still IN_PROGRESS.
    """

    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 6}),
        required=True,
        error_messages={
            "required": "Closing notes are required to submit the inspection.",
        },
    )

    def clean_notes(self):
        value = (self.cleaned_data.get("notes") or "").strip()
        if not value:
            raise forms.ValidationError(
                "Closing notes are required to submit the inspection.",
                code="required",
            )
        return value


class BaseInspectionResultFormSet(BaseModelFormSet):
    """Formset-level validation for the conducting form.

    Each row's ``outcome`` is required by the per-form ChoiceField, so
    missing outcomes produce per-form errors. This ``clean`` adds two
    additional guards:

    1. A form-count check (anti-tamper): the number of submitted forms
       must equal ``self.expected_count``, which the view attaches
       before calling ``is_valid``.
    2. A formset-level non-form error listing the unmarked codes so
       the template shows a single banner instead of forcing the
       inspector to hunt rows.
    """

    def clean(self):
        super().clean()
        expected = getattr(self, "expected_count", None)
        actual = self.total_form_count()
        if expected is not None and actual != expected:
            raise forms.ValidationError(
                f"Expected {expected} rows, got {actual}.",
                code="form_count_mismatch",
            )
        missing_codes = []
        for form in self.forms:
            if form.errors.get("outcome"):
                item = getattr(form, "checklist_item_obj", None)
                if item is not None:
                    missing_codes.append(item.code)
        if missing_codes:
            raise forms.ValidationError(
                f"These items need an outcome: {', '.join(missing_codes)}.",
                code="incomplete",
            )
