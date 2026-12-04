# frendj - French / English language learning web app

>  [!WARNING] This app is undergoing a major overhaul - check commit notes to avoid downloading version with broken views

## Current changes
- Completed refactoring all view classes for efficiency; next will refactor for standard Django recommended practices
- Implement classes through inheritance
- Adding alternative quiz views and improving quiz functionality, for example, fill in the blank exercies
- Revise user progress tracking and decay
- Improve quiz evaluation functions
- Reorganize modules into different levels of difficulty

## Description
A language learning application set up for learning French from English, written in Django 6.1. Multiple quiz modes to type or combine word tiles to translate sentences at varying difficulty. The app currently has 12K phrases with translations and set of distractor words for tile quizzes. The new quiz version improves GUI interaction with JavaScript and active CSS features to make quiz feedback more intuitive.

<img width="1440" height="856" alt="image" src="https://github.com/user-attachments/assets/9b4eefc1-927d-478f-b4cb-030a49a6dabe" />

Languages can be changed in the if you wish to create your own learning content. Phrases, translations and distractors can be loaded from a CSV file and edited by admin users in app froms.

### PosgreSQL Note
For development, using psycop2-binary installation. For **production** switch to psycopg2: https://www.psycopg.org/docs/install.html.

## Gallery
### Home page
<img width="1440" height="613" alt="image" src="https://github.com/user-attachments/assets/2619a221-8171-4b5a-a35e-9af9486fedde" />

### Quiz page for Learn View
Practice, Review and Exam quiz views use different algorithms to select phrases for testing. Exam requires user to enter correct accent to score points.
<img width="1440" height="882" alt="image" src="https://github.com/user-attachments/assets/8668bab8-6120-491e-b0d6-0ad02b332c08" />

### Quiz feedback page
<img width="1440" height="882" alt="image" src="https://github.com/user-attachments/assets/fd6a9f3c-50f3-4ee3-ba0c-5609cfcaf6ca" />

### Block learn view
Block view lets user click or drag word tiles into place.
<img width="1440" height="972" alt="image" src="https://github.com/user-attachments/assets/841aed66-9ee5-4065-b289-7cdff00adb41" />

### Module hub showing unlearned and learned module links to lessons
Search returns modules that include phrases with searched keywords.
<img width="1440" height="2732" alt="image" src="https://github.com/user-attachments/assets/8b2d9dad-74b9-46c9-ba20-69b1c655de2f" />

### Glossary page with search results
Browse all learning content directly with a search bar, including links to modules and scores for learned content.
<img width="1440" height="1172" alt="image" src="https://github.com/user-attachments/assets/4852830c-04e4-4f52-a0bc-5e14a1142be0" />

### Login and Signup forms
<img width="516" height="359" alt="image" src="https://github.com/user-attachments/assets/e01795ed-f932-47ef-9f62-5b44d2762657" /><img width="516" height="789" alt="image" src="https://github.com/user-attachments/assets/3916a95d-6c7b-4b41-9594-143ba1d1644b" />

## Staff / Admin Home Page
<img width="1440" height="1222" alt="image" src="https://github.com/user-attachments/assets/dd001117-1ed7-4c26-b505-88cb1cfb12c9" />

### Pages for adding and editing modules, phrases and translations
<img width="1440" height="559" alt="image" src="https://github.com/user-attachments/assets/aa28e9e2-2f0f-4c08-a594-75e81c346095" />
<img width="1440" height="770" alt="image" src="https://github.com/user-attachments/assets/7f77957a-e3e8-44a2-9037-6cf4e96f4838" />
<img width="1440" height="770" alt="image" src="https://github.com/user-attachments/assets/4ee4aa73-275d-4a31-a382-edcf9e1e3582" />
<img width="1320" height="668" alt="image" src="https://github.com/user-attachments/assets/7a02b5af-5d9c-4e07-8924-03bfe3952d52" />

### Mass edit pages to populate database from CSV files
Test form activates a CSV test
<img width="1384" height="683" alt="image" src="https://github.com/user-attachments/assets/08fcd87b-2dbc-4db4-8de3-da289d843492" />
Error result with small sample of errors for correction
<img width="1384" height="962" alt="image" src="https://github.com/user-attachments/assets/d6e53016-b82d-4ad6-875f-57d8f0dde65f" />
Import submit form shows the changes that will be made or returns errors with CSV that need to be fixed before submitting
<img width="1384" height="2007" alt="image" src="https://github.com/user-attachments/assets/95747ed4-e8cd-4c13-8263-e1f2db014fc1" />
Submit form with preview of changes
<img width="1440" height="908" alt="image" src="https://github.com/user-attachments/assets/0e4f0cb3-87e2-494e-8094-6d0d7118c2e3" />
#### Post update success message
<img width="1102" height="370" alt="image" src="https://github.com/user-attachments/assets/99bc2724-547b-496f-8814-ad25f397442b" />
