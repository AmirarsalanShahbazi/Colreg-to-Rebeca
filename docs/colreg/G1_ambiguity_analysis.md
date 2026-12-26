# تحلیل ابهام‌های COLREG در مجموعه G1 (قوانین ۲۸، ۲۹، ۳۰، ۳۳ و ۳۴)

این سند ابهام‌های حقوقی واقعی، موارد کم‌مشخصات (underspecified)، الزامات کیفی و وابستگی‌های بیرونی به سایر قوانین را در ۱۲ زیرمجموعه هدف G1 در مسیر `inputs/colreg/G1/` بررسی و دسته‌بندی می‌کند. برای جلوگیری از خلط لایه‌ها، باگ‌های پیاده‌سازی/پایپلاین و کمبودهای مدل `original_model.rebeca` به‌طور آگاهانه از ابهام‌های ذاتی مقررات جدا نگه داشته شده‌اند.

> **نکته:** نقل‌قول‌های اصلی انگلیسی قوانین COLREG برای حفظ دقت حقوقی بدون ترجمه و به‌صورت عین متن (verbatim) حفظ شده‌اند.

---

## محدوده: ۱۲ زیرمجموعه هدف G1

| قانون / زیرمجموعه | فایل منبع | متن اصلی انگلیسی (Verbatim) |
|---|---|---|
| `Rule28_main` | `inputs/colreg/G1/Rule28/28_main.txt` | A vessel constrained by her draught may, in addition to the lights prescribed for power-driven vessels in rule 23, exhibit where they can best be seen three all-round red lights in a vertical line, or a cylinder. |
| `Rule29_a_i` | `inputs/colreg/G1/Rule29/29_a_i.txt` | A vessel engaged on pilotage duty shall exhibit: at or near the masthead, two all-round lights in a vertical line, the upper being white and the lower red; |
| `Rule29_a_ii` | `inputs/colreg/G1/Rule29/29_a_ii.txt` | A vessel engaged on pilotage duty shall exhibit: when underway, in addition, sidelight and a sternlight; |
| `Rule29_a_iii` | `inputs/colreg/G1/Rule29/29_a_iii.txt` | A vessel engaged on pilotage duty shall exhibit: when at anchor, in addition to the lights prescribed in subparagraph (i), the light, lights or shape prescribed in Rule 30 for vessels at anchor. |
| `Rule29_b` | `inputs/colreg/G1/Rule29/29_b.txt` | A pilot vessel when not engaged on pilotage duty shall exhibit the lights or shapes prescribed for a similar vessel of her length. |
| `Rule30_a_i` | `inputs/colreg/G1/Rule30/30_a_i.txt` | A vessel at anchor shall exhibit where it can best be seen: in the fore part, an all-round white light or one ball; |
| `Rule30_a_ii` | `inputs/colreg/G1/Rule30/30_a_ii.txt` | A vessel at anchor shall exhibit where it can best be seen: at or near the stern and at a lower level than the light prescribed in sub-paragraph (i), an all-round white light |
| `Rule30_d_i` | `inputs/colreg/G1/Rule30/30_d_i.txt` | A vessel aground shall exhibit the lights prescribed in paragraph (a) or (b) of this Rule and in addition, where they can best be seen: two all-round red lights in a vertical line; |
| `Rule30_d_ii` | `inputs/colreg/G1/Rule30/30_d_ii.txt` | A vessel aground shall exhibit the lights prescribed in paragraph (a) or (b) of this Rule and in addition, where they can best be seen: three balls in a vertical line. |
| `Rule33_a` | `inputs/colreg/G1/Rule33/33_a.txt` | A vessel of 12 metres or more in length shall be provided with a whistle, a vessel of 20 metres or more in length shall be provided with a bell in addition to a whistle, and a vessel of 100 metres or more in length shall, in addition, be provided with a gong, the tone and sound of which cannot be confused with that of the bell. The whistle, bell and gong shall comply with the specification in Annex III to these Regulations. The bell or gong or both may be replaced by other equipment having the same respective sound characteristics, provided that manual sounding of the required signals shall always be possible. |
| `Rule33_b` | `inputs/colreg/G1/Rule33/33_b.txt` | A vessel of less than 12 metres in length shall not be obliged to carry the sound signalling appliances prescribed in paragraph (a) of this Rule but if she does not, she shall be provided with some other means of making an efficient sound signal. |
| `Rule34_f` | `inputs/colreg/G1/Rule34/34_f.txt` | If whistles are fitted on a vessel at a distance apart of more than 100 metres, one whistle only shall be used for giving manoeuvring and warning signals. |

---

## جدول خلاصه بر اساس دسته‌بندی ابهام

| دسته | تعداد | زیرمجموعه‌های متاثر | ابهام حقوقی واقعی در برابر کمبود پروژه | نیاز به نظر کارشناس حقوقی/دریایی؟ |
|---|---:|---|---|---|
| **الف. ابهام هنجاری (Normative)** (`may` / `shall` / جایگزینی / فصل «یا») | ۵ | `Rule28_main`, `Rule30_a_i`, `Rule33_a`, `Rule33_b` | ترکیبی: معنای مجوزدهی (`may`) و شروط فصلی نیاز به سیاست صریح صوری‌سازی دارند | بله (به‌ویژه برای قوانین `may`) |
| **ب. ارجاع‌ها و وابستگی‌های بیرونی** | ۸ | `Rule28_main`, `Rule29_a_iii`, `Rule29_b`, `Rule30_a_ii`, `Rule30_d_i`, `Rule30_d_ii`, `Rule33_a`, `Rule33_b` | ابهام ذاتی در متن قانون نیست؛ متن مرجع در زیرمجموعه حاضر وجود ندارد یا لینک نشده است | بله در مواردی که متن پیوست/بند بیرونی موجود نیست |
| **ج. مفاهیم عملیاتی و معنایی تعریف‌نشده** | ۷ | `Rule28_main`, `Rule29_a_i`, `Rule29_a_ii`, `Rule29_a_iii`, `Rule29_b`, `Rule30_a_i`, `Rule30_a_ii`, `Rule30_d_i`, `Rule30_d_ii` | مفهوم `underway` با لینک Rule 3(i) حل شد؛ سایر موارد در خارج از این زیرمجموعه یا حوزه عملیاتی تعریف می‌شوند | بله برای معیارهای عملیاتی خارج از زیرمجموعه |
| **د. الزامات کیفی مکانی و هندسی** | ۶ | `Rule28_main`, `Rule29_a_i`, `Rule30_a_i`, `Rule30_a_ii`, `Rule30_d_i`, `Rule30_d_ii` | عبارت‌های کیفی واقعی در متن قانون (جزئیات فنی به Annex I خارج از زیرمجموعه موکول شده) | بله مگر آن‌که آستانه‌های Annex I وارد شوند |
| **ه. کم‌مشخصاتی کمّی و ابعادی** | ۲ | `Rule29_a_i`, `Rule30_d_i`, `Rule30_d_ii`, `Rule33_a`, `Rule34_f` | تعداد/طول‌ها صریح‌اند؛ فاصله‌گذاری، برد نور و تلورانس‌ها در متن زیرمجموعه ذکر نشده‌اند | بله در صورت نیاز به آستانه‌های Annex I/III |
| **و. ابهام زمانی و وضعیت روز/شب** | ۳ | `Rule28_main`, `Rule30_a_i`, `Rule30_d_i`, `Rule30_d_ii`, `Rule33_a`, `Rule34_f` | تفکیک روز/شب از Rule 20 به ارث می‌رسد (در G1 موجود نیست)؛ مدت‌زمان `"always"` / `"when"` | بله (نیازمند لینک به Rule 20) |
| **ز. الزامات کیفی صوتی و تجهیزاتی** | ۴ | `Rule33_a`, `Rule33_b` | عبارت‌های کیفی واقعی بدون آستانه قابل اندازه‌گیری در متن Rule 33 | بله (استانداردهای آکوستیک / Annex III) |
| **ح. ابهام اختصاصی قانون (`Rule34_f`)** | ۱ | `Rule34_f` | ابهام حقوقی/زمانی واقعی در عبارت `"one whistle only"` | بله (الزامی) |

---

## ۵.۱ ابهام هنجاری (Normative Ambiguity)

1. **`Rule28_main` — مجوز (`"may"`) در برابر الزام (`"shall"`)**
   - **نقل‌قول اصلی:** `"A vessel constrained by her draught may, in addition to the lights prescribed for power-driven vessels in rule 23, exhibit where they can best be seen three all-round red lights in a vertical line, or a cylinder."`
   - **دسته:** الف (هنجاری).
   - **چه چیزی مبهم است:** فعل `"may"` بیانگر یک مجوز/اختیار است، نه یک الزام ایمنی اجباری. آیا در راستی‌آزمایی صوری باید (الف) *مجاز بودن* نمایش این سیگنال (دسترس‌پذیری/امکان) بررسی شود، (ب) بررسی شود که *اگر* شناور این سیگنال اختیاری را نمایش دهد قواعد تعداد/رنگ/شکل/خط عمودی رعایت شده باشد، یا (ج) صرفاً عدم نقض چراغ‌های Rule 23 چک شود؟
   - **چرا صوری‌سازی را پیچیده می‌کند:** تبدیل این بند به یک گزاره ایمنی بی‌قید و شرط مانند `constrained -> (red_lights == 3 || cylinder)` باعث سخت‌گیری بیش‌ازحد (over-constraining) می‌شود و شناوری را که به‌طور قانونی از نمایش این سیگنال اختیاری صرف‌نظر کرده، ناقض قانون معرفی می‌کند.
   - **حقوقی در برابر پروژه:** ساختار هنجاری واقعی در خود مقررات (باگ مدل نیست).
   - **قابل حل با تعاریف فعلی:** خیر.
   - **راه‌حل پیشنهادی (صرفاً پیشنهاد، نه فرض قطعی):** قوانین مجوزدهنده باید به‌صورت شرط صحت مشروط (`exhibits_cbd_signal -> valid_cbd_signal`) یا بررسی دسترس‌پذیری (CTL/reachability) صوری‌سازی شوند — آن هم تنها پس از تأیید کارشناس روی معنای مورد نظر.
   - **نیاز به شفاف‌سازی کارشناس:** بله.

2. **`Rule28_main` و `Rule30_a_i` — «یا»ی انحصاری در برابر فراگیر (`"or"` بین چراغ‌ها و اشکال روز)**
   - **نقل‌قول (`Rule28_main`):** `"...three all-round red lights in a vertical line, or a cylinder."`
   - **نقل‌قول (`Rule30_a_i`):** `"...an all-round white light or one ball;"`
   - **دسته:** الف (هنجاری) / و (زمینه روز و شب).
   - **چه چیزی مبهم است:** متن مستقل از `"or"` استفاده می‌کند بدون آن‌که مشخص کند آیا هر دو می‌توانند هم‌زمان نمایش داده شوند یا کدام مورد برای روز و کدام برای شب است.
   - **چرا صوری‌سازی را پیچیده می‌کند:** یک فصل بولی ساده (`lights || shape`) اجازه می‌دهد یک شناور فقط توپ روز را در شب یا فقط چراغ را در روز نمایش دهد، مگر آن‌که با Rule 20 مقید شود.
   - **حقوقی در برابر پروژه:** زمینه به ارث رسیده از Rule 20 (خارج از مجموعه G1)، نه تناقض ذاتی در قانون.
   - **قابل حل با تعاریف فعلی:** خیر (`Rule 20` در `inputs/colreg/G1/` وجود ندارد).
   - **راه‌حل پیشنهادی:** لینک دادن Rule 20(b)/(d) به‌جای ساختن گاردهای سلیقه‌ای برای روز/شب.
   - **نیاز به شفاف‌سازی کارشناس:** بله.

3. **`Rule33_a` — بند جایگزینی مجوزدهنده (`"may be replaced"`)**
   - **نقل‌قول اصلی:** `"The bell or gong or both may be replaced by other equipment having the same respective sound characteristics, provided that manual sounding of the required signals shall always be possible."`
   - **دسته:** الف (هنجاری).
   - **چه چیزی مبهم است:** جایگزینی اختیاری و مشروط به هر دو شرط «ویژگی‌های صوتی یکسان» و «امکان نواختن دستی» است؛ این بند الزام زنگ/گونگ فیزیکی را لغو می‌کند اما مشخص نمی‌کند آیا جایگزینی جزئی (مثلاً جایگزینی زنگ و حفظ گونگ) نیازمند رهگیری مستقل برای هر تجهیز است یا خیر.
   - **چرا صوری‌سازی را پیچیده می‌کند:** مدل‌سازی جایگزینی به‌عنوان یک متغیر بولی بی‌شرط، الزام زنگ/گونگ را تضعیف می‌کند؛ و مدل‌سازی الزام بدون استثنا باعث رد شدن شناورهای مجاز دارای تجهیزات صوتی معادل می‌شود.
   - **حقوقی در برابر پروژه:** ساختار هنجاری واقعی (استثنای مشروط بر یک الزام).
   - **قابل حل با تعاریف فعلی:** خیر.
   - **راه‌حل پیشنهادی:** نمایش استثناهای جایگزینی به تفکیک هر تجهیز و مشروط به هر دو شرط `same_respective_sound_characteristics` و `manual_sounding_possible`، در حالی که این دو شرط کیفی تا زمان تعریف رسمی، صریحاً حل‌نشده/بیرونی باقی بمانند.
   - **نیاز به شفاف‌سازی کارشناس:** بله.

4. **`Rule33_b` — معافیت (`"shall not be obliged"`) همراه با الزام جایگزین (`"but if she does not"`)**
   - **نقل‌قول اصلی:** `"A vessel of less than 12 metres in length shall not be obliged to carry the sound signalling appliances prescribed in paragraph (a) of this Rule but if she does not, she shall be provided with some other means of making an efficient sound signal."`
   - **دسته:** الف (هنجاری).
   - **چه چیزی مبهم است:** معافیت منفی، حمل مجموعه تجهیزات Rule 33(a) را پوشش می‌دهد؛ اما روشن نمی‌کند آیا حمل *جزئی* (مثلاً فقط سوت) شرط `"if she does not"` را فعال می‌کند یا خیر.
   - **چرا صوری‌سازی را پیچیده می‌کند:** گزاره `appliances_carried` ممکن است به‌صورت یک‌پارچه (اتمیک) یا به تفکیک هر تجهیز Rule 33(a) تفسیر شود.
   - **حقوقی در برابر پروژه:** ابهام واقعی در مرز انطباق جزئی بین `33(b)` و `33(a)`.
   - **قابل حل با تعاریف فعلی:** خیر.
   - **راه‌حل پیشنهادی:** حفظ قطبیت دقیق `input_sound_signalling_appliances_carried` (`value: false` برای `"if she does not"`) و مستندسازی صریح ابهام حمل جزئی.
   - **نیاز به شفاف‌سازی کارشناس:** بله.

---

## ۵.۲ ارجاع‌ها و وابستگی‌های بیرونی

هیچ‌یک از موارد زیر نقص ذاتی در نگارش حقوقی نیستند؛ بلکه **ارجاع‌های متقابلی هستند که متن مرجع آن‌ها در فایل زیرمجموعه حاضر وجود ندارد.** سازوکار `inputs/colreg/definitions/links.json` در مخزن فعلی تنها فایل `rule_3_i.json` (`underway`) را لینک می‌کند.

| زیرمجموعه | نقل‌قول اصلی | مرجع بیرونی مورد اشاره | موجود در `inputs/colreg/definitions/`؟ | اثر بر صوری‌سازی |
|---|---|---|---|---|
| `Rule28_main` | `"in addition to the lights prescribed for power-driven vessels in rule 23"` | COLREG Rule 23 | خیر (`G1/Rule23/*.txt` جداگانه وجود دارند ولی به‌عنوان تعریف JSON لینک نشده‌اند) | گزاره چراغ‌های پایه (`rule_23_lights_prescribed`) حل‌نشده/بیرونی می‌ماند |
| `Rule29_a_ii` | `"when underway"` | COLREG Rule 3(i) | **بله — در نسخه v2 لینک شد** (`inputs/colreg/definitions/links.json` ← `rule_3_i`) | اکنون به مؤلفه‌های `at_anchor`، `made_fast_to_shore` و `aground` باز می‌شود |
| `Rule29_a_iii` | `"in addition to the lights prescribed in subparagraph (i)"` | Rule 29(a)(i) | خیر | دو چراغ همه‌جانبه عمودی روی دکل (بالایی سفید، پایینی قرمز) در زیرمجموعه موجود نیست |
| `Rule29_a_iii` | `"the light, lights or shape prescribed in Rule 30 for vessels at anchor"` | COLREG Rule 30 | خیر (`G1/Rule30/*.txt` جداگانه وجود دارند ولی لینک نشده‌اند) | الزام سیگنال لنگر در زیرمجموعه حاضر موجود نیست |
| `Rule29_b` | `"the lights or shapes prescribed for a similar vessel of her length"` | چندین قانون بر اساس نوع و طول شناور (مانند Rule 23، 25، 27 و ...) | خیر | ارجاع باز به قوانین متعدد؛ حتی نام «شناور مشابه» مشخص نشده است |
| `Rule30_a_ii` | `"at a lower level than the light prescribed in sub-paragraph (i)"` | Rule 30(a)(i) | خیر | قید ارتفاع نسبی بدون دانستن ارتفاع چراغ بند (i) قابل بررسی نیست |
| `Rule30_d_i`, `Rule30_d_ii` | `"the lights prescribed in paragraph (a) or (b) of this Rule"` | Rule 30(a) و Rule 30(b) (به‌اضافه Rule 20 برای روز/شب) | خیر (`30_b` در G1 موجود نیست) | چراغ‌های لنگر پایه (`(a)` یا `(b)`) و آستانه طول ۵۰ متر در `30(b)` موجود نیست |
| `Rule33_a` | `"comply with the specification in Annex III to these Regulations"` | COLREG Annex III | خیر | مشخصات فنی فرکانس، شدت، ابعاد و برد شنیداری کاملاً غایب است |
| `Rule33_b` | `"sound signalling appliances prescribed in paragraph (a) of this Rule"` | Rule 33(a) | خیر (به‌صورت `G1/Rule33/33_a.txt` وجود دارد ولی لینک نشده) | گزاره به الزامات تجهیزاتی Rule 33(a) وابسته است |

- **یادداشت درباره `"similar vessel of her length"` (`Rule29_b`):** برخلاف `Rule 23` یا `Rule 30`، این عبارت شماره قانون خاصی را نام نمی‌برد؛ تعیین قانون حاکم به نوع پیشران و وضعیت عملیاتی شناور (موتوری، بادبانی، یدک‌کش و ...) و طول آن وابسته است. این مورد ترکیبی از ارجاع بیرونی و **کم‌مشخصاتی معنایی واقعی** است که نیازمند نظر کارشناس است.
- **یادداشت درباره `Rule30_d_i` و `Rule30_d_ii`:** هر دو به `"paragraph (a) or (b)"` ارجاع می‌دهند. بند `(a)` به‌صورت جزئی در `30_a_i`/`30_a_ii` وجود دارد، اما بند `(b)` (شناورهای کوچک‌تر از ۵۰ متر) در مجموعه G1 موجود نیست.

---

## ۵.۳ مفاهیم عملیاتی و معنایی تعریف‌نشده

| مفهوم | زیرمجموعه‌ها | در بخش دیگری از COLREG تعریف شده؟ | وضعیت در پروژه | نیاز به کارشناس؟ |
|---|---|---|---|---|
| `underway` | `Rule29_a_ii` | **بله — Rule 3(i)** (`not at anchor, or made fast to the shore, or aground`) | **در نسخه v2 لینک شد** (`rule_3_i.json` در `links.json`)؛ خود مؤلفه‌ها در `original_model.rebeca` مدل نشده‌اند | خیر برای تعریف؛ بله اگر گذار وضعیت مدل شود |
| `constrained by her draught` | `Rule28_main` | بله — Rule 3(h) (خارج از زیرمجموعه/تعاریف G1) | در `inputs/colreg/definitions/` و `original_model.rebeca` موجود نیست | بله (در صورت صوری‌سازی پیش‌شرط، متن Rule 3(h) لازم است) |
| `engaged on pilotage duty` / `not engaged on pilotage duty` | `Rule29_a_i`, `Rule29_a_ii`, `Rule29_a_iii`, `Rule29_b` | تعریف رسمی در Rule 3 ندارد (وضعیت عملیاتی) | در تعاریف و `original_model.rebeca` موجود نیست | بله (شرایط شروع و پایان مأموریت راهنمایی) |
| `at anchor` | `Rule29_a_iii`, `Rule30_a_i`, `Rule30_a_ii` | در Rule 3(i) اشاره شده ولی تعریف رسمی در Rule 3 ندارد | مؤلفه‌ای در `rule_3_i.json`؛ در `original_model.rebeca` موجود نیست | بله (مثلاً رها شدن لنگر در برابر گرفتن بستر یا جمع کردن لنگر) |
| `aground` | `Rule30_d_i`, `Rule30_d_ii` | در Rule 3(i) اشاره شده ولی تعریف رسمی در Rule 3 ندارد | مؤلفه‌ای در `rule_3_i.json`؛ در `original_model.rebeca` موجود نیست | بله (شرط تماس با بستر / به گل نشستن) |
| `similar vessel of her length` | `Rule29_b` | تعریف صریح در Rule 29(b) ندارد | در تعاریف و `original_model.rebeca` موجود نیست | بله (ارجاع به کلاس پیشران/فعالیت شناور) |
| `all-round light` / `sidelight` / `sternlight` / `ball` / `cylinder` | `Rule28_main`, `Rule29_a_i..ii`, `Rule30_a_i..ii`, `Rule30_d_i..ii` | بله — Rule 21 (چراغ‌ها) و Annex I (اشکال)، خارج از G1 | در تعاریف موجود نیست؛ `original_model.rebeca` تنها پرچم‌های بولی عمومی بدون رنگ، قوس، تعداد یا شکل روز دارد | بله در صورت صوری‌سازی قوس/رنگ/ابعاد |

---

## ۵.۴ الزامات کیفی مکانی، هندسی و صوتی

### بندهای کیفی مکانی و هندسی
1. **`"where they can best be seen"` / `"where it can best be seen"`** (`Rule28_main`, `Rule30_a_i`, `Rule30_a_ii`, `Rule30_d_i`, `Rule30_d_ii`)
   - **توضیح:** بهینه‌سازی ذهنی دیداری؛ وابسته به روسازه، دکل‌بندی، زوایای انسداد و دید ناظر است که در متن قانون بیان نشده است.
   - **حقوقی در برابر پروژه:** الزام کیفی واقعی در Rule 28/30 (Annex I بخشی از جزئیات هندسی را خارج از G1 ارائه می‌دهد).
   - **نکته صوری‌سازی:** بدون مدل‌سازی سه‌بعدی دید/انسداد یا یک فرض بولی انتزاعی صریح، به‌طور وفادارانه قابل راستی‌آزمایی نیست.
2. **`"at or near the masthead"`** (`Rule29_a_i`)
   - **توضیح:** واژه `"near"` هیچ تلورانس عددی در متن Rule 29(a)(i) ندارد.
   - **حقوقی در برابر پروژه:** کم‌مشخصاتی واقعی مکانی/کمّی در متن قانون (فاصله‌گذاری جزئی در Annex I آمده است).
3. **`"in the fore part"`** (`Rule30_a_i`)
   - **توضیح:** هیچ مرز مختصات طولی میان «بخش جلو» و میانه کشتی تعیین نشده است.
   - **حقوقی در برابر پروژه:** کم‌مشخصاتی واقعی مکانی در Rule 30(a)(i).
4. **`"at or near the stern"`** (`Rule30_a_ii`)
   - **توضیح:** واژه `"near"` تلورانس فاصله عددی از پاشنه ندارد.
   - **حقوقی در برابر پروژه:** کم‌مشخصاتی واقعی مکانی در Rule 30(a)(ii).
5. **`"at a lower level than the light prescribed in sub-paragraph (i)"`** (`Rule30_a_ii`)
   - **توضیح:** نامساوی اکید کیفی `height(stern_light) < height(fore_light)` بدون حداقل فاصله عمودی (نیازمند ارجاع به بند `(i)` و متغیر ارتفاع عمودی).
   - **حقوقی در برابر پروژه:** رابطه ترتیبی به‌لحاظ ساختاری روشن است اما به ارجاع بیرونی `(i)` و متغیر ارتفاع غایب در `original_model.rebeca` وابسته است.
6. **`"in a vertical line"`** (`Rule28_main`, `Rule29_a_i`, `Rule30_d_i`, `Rule30_d_ii`)
   - **توضیح:** حداقل/حداکثر فاصله عمودی یا تلورانس هم‌خطی در این بندها ذکر نشده است (Annex I فاصله‌گذاری را بر اساس طول شناور خارج از G1 مشخص می‌کند).
   - **حقوقی در برابر پروژه:** عبارت کیفی در متن قانون؛ مقادیر فاصله در Annex I (بیرونی) قرار دارند.

### بندهای کیفی صوتی و تجهیزاتی
7. **`"the tone and sound of which cannot be confused with that of the bell"`** (`Rule33_a`)
   - **توضیح:** معیار ادراکی تمایز صوتی بدون باند فرکانس، هارمونیک، طنین یا آستانه روان‌آکوستیک در Rule 33(a).
   - **حقوقی در برابر پروژه:** الزام کیفی واقعی در متن قانون.
8. **`"having the same respective sound characteristics"`** (`Rule33_a`)
   - **توضیح:** فهرست ویژگی‌های صوتی لازم برای انطباق (SPL، فرکانس پایه، میرایی، برد شنیداری، الگوی جهت‌دار) بیان نشده است.
   - **حقوقی در برابر پروژه:** الزام کیفی/کم‌مشخصات واقعی (با پیوند جزئی به Annex III).
9. **`"provided that manual sounding of the required signals shall always be possible"`** (`Rule33_a`)
   - **توضیح:** حالت‌های خرابی (قطع کامل برق، خرابی پنوماتیک، محدودیت نیروی انسانی) و معنای `"always"` تعریف نشده‌اند.
   - **حقوقی در برابر پروژه:** الزام عملیاتی/کیفی واقعی.
10. **`"some other means of making an efficient sound signal"`** (`Rule33_b`)
    - **توضیح:** عبارت `"some other means"` باز است و `"efficient"` آستانه عددی دسی‌بل، مدت‌زمان یا برد شنیداری در Rule 33(b) ندارد.
    - **حقوقی در برابر پروژه:** الزام کیفی واقعی در متن قانون.

### کم‌مشخصاتی کمّی / واحدها
- **`Rule33_a`، `Rule33_b`، `Rule34_f`:** آستانه‌های حقوقی **صریح** هستند (`12 metres`، `20 metres`، `100 metres` طول؛ `more than 100 metres` فاصله سوت‌ها). نبودِ برچسب `@unit` روی `Ship.ship_length` در `inputs/rebeca/original_model.rebeca` (و تقسیم `s_length` بر `SCALING_FACTOR = 100` در `MapServer`) **یک شکاف مستندسازی مدل است، نه ابهام حقوقی.**

---

## ۵.۵ ابهام زمانی و زمینه روز/شب

1. **غیاب زمینه روز/شب در `Rule30_d_i` و `Rule30_d_ii` (و همچنین `Rule28_main` و `Rule30_a_i`)**
   - **نقل‌قول (`Rule30_d_i`):** `"A vessel aground shall exhibit the lights prescribed in paragraph (a) or (b) of this Rule and in addition, where they can best be seen: two all-round red lights in a vertical line;"`
   - **نقل‌قول (`Rule30_d_ii`):** `"A vessel aground shall exhibit the lights prescribed in paragraph (a) or (b) of this Rule and in addition, where they can best be seen: three balls in a vertical line."`
   - **تحلیل:** هیچ‌یک از دو فایل `30_d_i.txt` و `30_d_ii.txt` به غروب، طلوع، روز، شب یا دید محدود اشاره نمی‌کنند. بدون Rule 20 (پوشه `inputs/colreg/G1/Rule20` در مخزن **وجود ندارد**)، صوری‌سازی مستقیم `stmt04` / `stmt05` گزاره‌های **بی‌شرط** به ازای `aground == true` تولید می‌کند — که به‌اشتباه نمایش هم‌زمان سه توپ روز در شب و دو چراغ قرمز در روشنایی روز را الزام‌آور می‌کند!
   - **حقوقی در برابر پروژه:** تناقضی در خود COLREG نیست؛ رژیم زمانی از **Rule 20** (خارج از زیرمجموعه G1) به ارث می‌رسد.
   - **راه‌حل پیشنهادی:** گاردهای ساختگی `is_day` / `is_night` را در استخراج‌گر یا سنتز اختراع نکنید؛ ابتدا Rule 20 به‌عنوان تعریف بیرونی لینک شود و تا آن زمان نبودِ زمینه روز/شب روی هر ویژگی تولیدشده برای `Rule30_d_i` / `Rule30_d_ii` صریحاً ثبت بماند.
   - **نیاز به شفاف‌سازی کارشناس:** بله (تأیید دامنه Rule 20(b)/(c)/(d) و تعامل با دید محدود).

2. **زمان‌بندی گذار وضعیت‌های عملیاتی (`"when underway"`, `"when at anchor"`, `"when not engaged on pilotage duty"`)**
   - **زیرمجموعه‌ها:** `Rule29_a_ii`, `Rule29_a_iii`, `Rule29_b`, `Rule30_a_i`, `Rule30_d_i`, `Rule30_d_ii`.
   - **تحلیل:** قوانین مهلت زمانی (به گام‌های گسسته یا میلی‌ثانیه در Rebeca) برای روشن یا خاموش کردن چراغ‌ها/اشکال هنگام تغییر وضعیت عملیاتی تعیین نمی‌کنند.
   - **حقوقی در برابر پروژه:** شکاف انتزاعی ذاتی میان الزامات پیوسته حقوقی و گذارهای زمانی گسسته اکتورها.

---

## ۵.۶ ابهام اختصاصی قانون: `Rule34_f` (`"one whistle only"`)

- **نقل‌قول اصلی:** `"If whistles are fitted on a vessel at a distance apart of more than 100 metres, one whistle only shall be used for giving manoeuvring and warning signals."`
- **دسته:** ح (ابهام معنایی و زمانی اختصاصی قانون).
- **چه چیزی مبهم است:** دو تفسیر صوری کاملاً متفاوت وجود دارد:
  1. **ثبات روی یک سوت واحد (در کل سفر / نشست / به‌طور دائمی):** پس از انتخاب/استفاده از سوت مشخص `w`، باید *همان* سوت برای تمام سیگنال‌های مانور و هشدار به کار رود (`G (use(w1) -> G !use(w2))`).
  2. **انحصار لحظه‌ای (عدم هم‌زمانی):** در هر لحظه یا هنگام ارسال هر سیگنال، *حداکثر یک سوت* مجاز به صدا درآمدن است (`G !(whistle1_sounding && whistle2_sounding)`) و جابه‌جایی بین دو سوت در زمان‌های متفاوت مجاز است.
- **چرا صوری‌سازی را پیچیده می‌کند:** این دو گزاره به‌لحاظ منطقی هم‌ارز نیستند. انتخاب (۲) تعویض سوت را می‌پذیرد که ناقض (۱) است؛ انتخاب (۱) استفاده از سوت پشتیبان را رد می‌کند که منطبق بر (۲) است. افزون بر این، `"distance apart of more than 100 metres"` مشخص نمی‌کند آیا فاصله طولی است یا خط مستقیم سه‌بعدی، و `"manoeuvring and warning signals"` به سیگنال‌های تعریف‌شده در سایر بندهای Rule 34 (`34(a)–(e)`) ارجاع می‌دهد.
- **حقوقی در برابر پروژه:** ابهام حقوقی/زمانی واقعی در متن Rule 34(f).
- **قابل حل با تعاریف فعلی:** خیر.
- **راه‌حل پیشنهادی:** هیچ‌یک از دو تفسیر را به‌صورت پنهان در کد انتخاب نکنید؛ هر دو تفسیر را به‌عنوان فرض باز (`open_assumptions`) ثبت کنید تا کارشناس دریایی/حقوقی کمیّت‌سنج زمانی مورد نظر را تأیید کند.
- **نیاز به شفاف‌سازی کارشناس:** بله (الزامی).

---

## جمع‌بندی تفکیک: ابهام حقوقی در برابر شکاف مدل و باگ پایپلاین

| نوع مسئله | نمونه‌ها | لایه صحیح حل مسئله |
|---|---|---|
| **ابهام حقوقی واقعی** | `"may"` در `Rule28`، `"cannot be confused"` / `"same respective sound characteristics"` در `Rule33(a)`، `"efficient"` در `Rule33(b)`، `"one whistle only"` در `Rule34(f)` | شفاف‌سازی کارشناس حقوقی/دریایی + ثبت صریح در `open_assumptions` |
| **ارجاع به قوانین بیرونی غایب در زیرمجموعه** | `Rule 20` (روز/شب)، `Rule 23`، `Rule 30`، `Annex III`، `Rule 33(a)`، `Rule 3(h)`، `subparagraph (i)` | لینک‌دهی تعاریف مشترک (`links.json`) مانند لینک `Rule29_a_ii` → `rule_3_i` |
| **شکاف مستندسازی یا بازنمایی در مدل** | نبود `@unit` روی `ship_length`؛ ثابت بودن پرچم‌های چراغ روی `true` بدون تغییر در زمان اجرا؛ نبود اشکال روز، سوت/زنگ/گونگ، و وضعیت‌های راهنمایی/لنگر/به گل نشستن | حاشیه‌نویسی `rebeca_understanding`، `model_refinement` (`input_*` / `obs_*`)، یا توسعه مدل دامنه جدید |
| **باگ‌های پایپلاین و اعتبارسنجی** | اتصال عدد به بولی در `Rule29_a_i`، تعارض `limitations` و `boolean_predicates` در `Rule29_b`، تکرار `(entity, concept)` در `Rule33_a`، قطبیت `value: false` در `Rule33_b`، `DEFAULT_OUTPUT_TOKENS`، شواهد `documented` و ارتباط `FIELD_OF_VIEW -> fov` | اصلاح کد و راهنمای ایجنت‌ها (انجام‌شده در نسخه v2) |
