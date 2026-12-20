from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import Specialization, TrainerProfile, User


class TrainerProfileUpdateTests(TestCase):
    def setUp(self):
        self.api_client = APIClient()
        self.spec_strength = Specialization.objects.create(name="Strength", is_active=True)
        self.spec_yoga = Specialization.objects.create(name="Yoga", is_active=True)
        self.trainer = User.objects.create_user(
            email="edit-trainer@fitnexa.com",
            password="Password123!",
            role=User.Role.TRAINER,
            is_verified=True,
        )
        self.profile = TrainerProfile.objects.create(
            user=self.trainer,
            first_name="Old",
            last_name="Trainer",
            phone="9876543210",
            bio="Experienced strength coach helping beginners.",
            experience=4,
            specialization=self.spec_strength,
            certificate="trainer/certificates/initial.pdf",
            approval_status=TrainerProfile.ApprovalStatus.APPROVED,
        )
        self.url = reverse("trainer-profile")

    def test_trainer_can_update_profile_fields_without_reuploading_certificate(self):
        self.api_client.force_authenticate(user=self.trainer)
        res = self.api_client.patch(
            self.url,
            {
                "first_name": "Updated",
                "last_name": "Coach",
                "phone": "9123456780",
                "bio": "Updated certified personal trainer focused on mobility and strength.",
                "experience": 7,
                "specialization": self.spec_yoga.id,
            },
            format="multipart",
        )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data["success"])
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.first_name, "Updated")
        self.assertEqual(self.profile.last_name, "Coach")
        self.assertEqual(self.profile.phone, "9123456780")
        self.assertEqual(self.profile.experience, 7)
        self.assertEqual(self.profile.specialization_id, self.spec_yoga.id)
        self.assertEqual(self.profile.approval_status, TrainerProfile.ApprovalStatus.APPROVED)

    def test_trainer_update_rejects_invalid_phone_or_certificate_type(self):
        self.api_client.force_authenticate(user=self.trainer)

        bad_phone = self.api_client.patch(
            self.url,
            {"phone": "0123456789"},
            format="multipart",
        )
        self.assertEqual(bad_phone.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("phone", bad_phone.data["errors"])

        bad_cert = SimpleUploadedFile(
            "notes.txt",
            b"plain text",
            content_type="text/plain",
        )
        bad_file_res = self.api_client.patch(
            self.url,
            {"certificate": bad_cert},
            format="multipart",
        )
        self.assertEqual(bad_file_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("certificate", bad_file_res.data["errors"])

    def test_trainer_can_replace_certificate_pdf(self):
        self.api_client.force_authenticate(user=self.trainer)
        pdf_file = SimpleUploadedFile(
            "new_cert.pdf",
            b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF",
            content_type="application/pdf",
        )
        with patch.object(
            TrainerProfile._meta.get_field("certificate").storage,
            "save",
            return_value="trainer/certificates/new_cert.pdf",
        ), patch.object(
            TrainerProfile._meta.get_field("certificate").storage,
            "url",
            return_value="https://example.com/new_cert.pdf",
        ):
            res = self.api_client.patch(
                self.url,
                {"certificate": pdf_file},
                format="multipart",
            )

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.certificate.name, "trainer/certificates/new_cert.pdf")

    def test_missing_profile_returns_404_and_client_forbidden(self):
        unonboarded = User.objects.create_user(
            email="new-trainer@fitnexa.com",
            password="Password123!",
            role=User.Role.TRAINER,
            is_verified=True,
        )
        self.api_client.force_authenticate(user=unonboarded)
        missing_res = self.api_client.patch(self.url, {"bio": "Long enough trainer bio text"})
        self.assertEqual(missing_res.status_code, status.HTTP_404_NOT_FOUND)

        client_user = User.objects.create_user(
            email="not-trainer@fitnexa.com",
            password="Password123!",
            role=User.Role.CLIENT,
            is_verified=True,
        )
        self.api_client.force_authenticate(user=client_user)
        forbidden_res = self.api_client.patch(self.url, {"bio": "Long enough trainer bio text"})
        self.assertEqual(forbidden_res.status_code, status.HTTP_403_FORBIDDEN)
