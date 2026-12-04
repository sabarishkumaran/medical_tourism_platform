from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .context_processors import invalidate_cms_cache
from .models import PageContent
from .seed_data import DEFAULT_CMS_BLOCKS, ensure_default_cms_content

User = get_user_model()


class PageEditorTests(TestCase):
    def setUp(self):
        invalidate_cms_cache()
        ensure_default_cms_content()
        self.admin_user = User.objects.create_user(
            username='cms_admin',
            email='cms_admin@example.com',
            password='strong-password-123',
            role='ADMIN',
            is_superuser=True,
        )
        self.patient_user = User.objects.create_user(
            username='cms_patient',
            email='cms_patient@example.com',
            password='strong-password-123',
            role='PATIENT',
        )
        self.editor_url = reverse('cms_page_editor')

    def test_seed_is_idempotent(self):
        initial_count = PageContent.objects.count()
        self.assertEqual(initial_count, len(DEFAULT_CMS_BLOCKS))
        created_again = ensure_default_cms_content()
        self.assertEqual(created_again, 0)
        self.assertEqual(PageContent.objects.count(), initial_count)

    def test_access_control(self):
        # Anonymous redirected to login
        resp = self.client.get(self.editor_url)
        self.assertEqual(resp.status_code, 302)

        # Patient denied and redirected
        self.client.force_login(self.patient_user)
        resp = self.client.get(self.editor_url)
        self.assertEqual(resp.status_code, 302)

        # Admin allowed
        self.client.force_login(self.admin_user)
        resp = self.client.get(self.editor_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Page Content Editor')

    def test_update_text_and_image_reflects_on_public_page(self):
        self.client.force_login(self.admin_user)

        title_block = PageContent.objects.get(key='about_hero_title')
        img_block = PageContent.objects.get(key='about_hero_image')

        # 1x1 transparent GIF for image upload test
        tiny_gif = (
            b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!'
            b'\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00'
            b'\x00\x02\x02D\x01\x00;'
        )
        uploaded_img = SimpleUploadedFile('test_hero.gif', tiny_gif, content_type='image/gif')

        post_data = {
            'page': 'about',
            'action': 'save_page',
            f'text_{title_block.id}': 'Custom About Headline',
            f'image_file_{img_block.id}': uploaded_img,
            f'image_url_{img_block.id}': img_block.image_url,
        }
        # Include other about blocks unchanged
        for item in PageContent.objects.filter(page='about'):
            if item.id not in (title_block.id, img_block.id):
                if item.content_type == 'IMAGE':
                    post_data[f'image_url_{item.id}'] = item.image_url
                else:
                    post_data[f'text_{item.id}'] = item.text_value

        resp = self.client.post(f"{self.editor_url}?page=about", post_data, follow=True)
        self.assertEqual(resp.status_code, 200)

        title_block.refresh_from_db()
        img_block.refresh_from_db()
        self.assertEqual(title_block.text_value, 'Custom About Headline')
        self.assertTrue(bool(img_block.image))

        # Verify live public page renders the updated headline and uploaded image URL
        about_resp = self.client.get(reverse('about'))
        self.assertEqual(about_resp.status_code, 200)
        self.assertContains(about_resp, 'Custom About Headline')
        self.assertContains(about_resp, img_block.image.url)

        # Clean up uploaded test file
        img_block.image.delete(save=False)

    def test_reset_page_defaults(self):
        self.client.force_login(self.admin_user)
        block = PageContent.objects.get(key='contact_hotline')
        block.text_value = '+1 (999) 000-0000'
        block.save()

        resp = self.client.post(
            f"{self.editor_url}?page=contact",
            {'page': 'contact', 'action': 'reset_page'},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        block.refresh_from_db()
        self.assertEqual(block.text_value, block.default_value)

    def test_reset_image_removes_image_to_show_bg_color(self):
        self.client.force_login(self.admin_user)
        img_block = PageContent.objects.get(key='contact_hero_image')

        post_data = {
            'page': 'contact',
            'action': 'save_page',
            f'reset_image_{img_block.id}': '1',
        }
        for item in PageContent.objects.filter(page='contact'):
            if item.id != img_block.id:
                if item.content_type == 'IMAGE':
                    post_data[f'image_url_{item.id}'] = item.image_url
                else:
                    post_data[f'text_{item.id}'] = item.text_value

        resp = self.client.post(f"{self.editor_url}?page=contact", post_data, follow=True)
        self.assertEqual(resp.status_code, 200)

        img_block.refresh_from_db()
        self.assertFalse(bool(img_block.image))
        self.assertEqual(img_block.image_url, '')
        self.assertEqual(img_block.get_value(), '')

        contact_resp = self.client.get(reverse('contact'))
        self.assertEqual(contact_resp.status_code, 200)
        self.assertNotContains(contact_resp, 'alt="Customer Support"')
