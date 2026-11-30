from django.contrib import admin

from . import models

for m in (models.CourseCategory, models.InstructorProfile, models.Course, models.Lesson, models.Enrollment, models.Assignment,
          models.Submission, models.Quiz, models.Question, models.QuizAttempt, models.Certificate, models.LearningPath,
          models.DiscussionThread, models.DiscussionPost, models.LiveClass, models.InstitutionalLicense, models.ContentReport,
          models.InstructorEarning):
    admin.site.register(m)
