#
# django-codenerix
#
# Codenerix GNU
#
# Project URL : http://www.codenerix.com
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import base64
import importlib
import io
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, cast, overload

try:
    import pyotp
except ImportError:
    pyotp = None  # type: ignore

# System
import os
import random
import time
import zipfile
from datetime import date, datetime
from uuid import UUID
from xml.dom import minidom
from xml.parsers.expat import ExpatError

from dateutil.tz import tzutc
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.serializers.json import DjangoJSONEncoder

# Django
from django.db.models import Q
from django.http import HttpRequest, HttpResponseRedirect, QueryDict
from django.shortcuts import render
from django.template import TemplateDoesNotExist
from django.template.loader import get_template as django_get_template
from django.urls import reverse_lazy
from django.utils import dateparse, timezone
from django.utils.encoding import smart_str
from django.utils.http import urlsafe_base64_encode
from django.utils.safestring import SafeString
from django.utils.translation import gettext_lazy as __
from django.views.generic.base import View
from unidecode import unidecode
from yattag import Doc


def epochdate(timestamp):
    """
    Convet an epoch date to a tuple in format ("yyyy-mm-dd","hh:mm:ss")
    Example: "1023456427" -> ("2002-06-07","15:27:07")

    Parameters:
    - `timestamp`: date in epoch format
    """

    dt = datetime.fromtimestamp(float(timestamp)).timetuple()
    fecha = f"{dt.tm_year:d}-{dt.tm_mon:02d}-{dt.tm_mday:02d}"
    hora = f"{dt.tm_hour:02d}:{dt.tm_min:02d}:{dt.tm_sec:02d}"
    return (fecha, hora)


def date2string(dtime, formt, default):
    if dtime:
        if ("year" in dir(dtime)) and (dtime.year < 1900):
            return default
        elif isinstance(dtime, str):
            return dtime
        else:
            return dtime.strftime(formt)
    else:
        return default


@overload
def dt_to_tz(value: datetime) -> datetime: ...


@overload
def dt_to_tz(value: None) -> None: ...


def dt_to_tz(value: datetime | None) -> datetime | None:
    # Naive fields (USE_TZ=False) hold wall-clock time in TIME_ZONE; aware
    # client instants must be converted there before stripping tzinfo.
    if value is not None and timezone.is_aware(value) and not settings.USE_TZ:
        value = timezone.make_naive(value, timezone.get_default_timezone())
    return value


def daterange_filter(
    value: dict[str, datetime | str], variable: str, variable_end: str | None = None
) -> dict[str, datetime | None]:
    if isinstance(value["startDate"], str):
        start_dt = dateparse.parse_datetime(value["startDate"])
    else:
        start_dt = value["startDate"]
    if isinstance(value["endDate"], str):
        end_dt = dateparse.parse_datetime(value["endDate"])
    else:
        end_dt = value["endDate"]

    # Convert to field timezone if necessary
    start = dt_to_tz(start_dt)
    end = dt_to_tz(end_dt)

    # Set variable_end to variable if not provided
    if variable_end is None:
        variable_end = variable

    # Build the filter dictionary
    result = {
        f"{variable}__gte": start,
        f"{variable_end}__lte": end,
    }
    return result


def timezone_serialize(d, prettify=False):
    if d is None:
        result = None
    else:
        if d.tzinfo:
            d = d.astimezone(tzutc()).replace(tzinfo=None)
        if prettify:
            result = d.strftime(settings.DATETIME_INPUT_FORMATS[0])
        else:
            result = d.isoformat() + "Z"
    return result


def timezone_deserialize(string):
    if string is None:
        result = None
    else:
        result = dateparse.parse_datetime(string)
    return result


def zeropad(number, width):
    return "{number:0{width}d}".format(width=width, number=number)


def monthname(value):
    if value == 1:
        return __("January")
    elif value == 2:
        return __("February")
    elif value == 3:
        return __("March")
    elif value == 4:
        return __("April")
    elif value == 5:
        return __("May")
    elif value == 6:
        return __("June")
    elif value == 7:
        return __("July")
    elif value == 8:
        return __("August")
    elif value == 9:
        return __("September")
    elif value == 10:
        return __("October")
    elif value == 11:
        return __("November")
    elif value == 12:
        return __("December")
    else:
        return None


# Name unify
def nameunify(name, url=False):
    # Make unicode
    name = smart_str(name)

    # Get it on lower
    namelow = unidecode(name).lower().strip(" \t\n\r")

    # Define valid characters
    allowed_characters = "abcdefghijklmnopqrstuvwxyz0123456789_-"
    if url:
        namelow = namelow.replace(" ", "-").replace("_", "-")
    else:
        namelow = namelow.replace("-", "").replace(" ", "_")

    # Replace all unknown characters
    result = ""
    for c in namelow:
        if c in allowed_characters:
            result += c

    if result[-1] in ("-", "_"):
        result = nameunify(result[0:-1], url)
    # Return the cleaned result
    return result


def get_profile(user, admingroup="Admins"):
    # Check if it has admin rights admin
    try:
        is_admin = bool(user.is_superuser or user.groups.get(name=admingroup))
    except Exception:
        is_admin = False

    if is_admin:
        # Administrator use root
        profile = "admin"
    else:
        profile = None

    # Return profile
    return profile


def get_profiled_paths(path, user, lang, extension):
    paths = []
    if user:
        # Check if it has admin rights admin
        profile = get_profile(user)

        # Define the base_path to use
        paths.append(f"{user.username}.{lang}")
        paths.append(user.username)
        if profile:
            paths.append(f"{profile}.{lang}")
            paths.append(profile)
        if profile != "admin":
            paths.append(f"user.{lang}")
            paths.append("user")

        # Add group paths
        if user.groups.count():
            for group in user.groups.all():
                paths.append(f"{group.name.lower()}.{lang}")
                paths.append(group.name.lower())

    # Add an empty path
    paths.append(lang)
    paths.append("")

    # Split path name
    pathsp = path.split(".")
    if pathsp[-1] == extension:
        basepath = ".".join(pathsp[:-1])
    else:
        basepath = path

    # Return paths and basepath
    return (paths, basepath)


def get_template(template, user, lang, extension="html", raise_error=True):
    # Get profiled paths
    (templates, templatepath) = get_profiled_paths(
        template,
        user,
        lang,
        extension,
    )

    # Check templates
    test = []
    found = None
    for temp in templates:
        if len(temp):
            addon = f".{temp}"
        else:
            addon = ""
        target = f"{templatepath}{addon}.{extension}"
        test.append(target)
        try:
            django_get_template(target)
            found = target
            break
        except TemplateDoesNotExist:
            pass

    # Return target template
    if found:
        return found
    else:
        if raise_error:
            raise OSError(
                f"I couldn't find a valid template, I have tried: {test}",
            )
        else:
            return test


def get_static(desired, user, lang, default, extension="html", relative=False):
    # Get profiled paths
    (paths, basepath) = get_profiled_paths(desired, user, lang, extension)

    # Check paths
    found = None
    for temp in paths:
        if len(temp):
            addon = f".{temp}"
        else:
            addon = ""
        target = f"{basepath}{addon}.{extension}"

        # DEBUG
        if getattr(settings, "DEBUG_STATICS", False):
            debug_path = os.path.join(settings.STATIC_ROOT, target)
            exists = os.path.exists(debug_path)
            if exists:
                print(f"{debug_path} ---> {exists}")
            else:
                print(f".    {debug_path} ---> {exists}")

        if (
            hasattr(settings, "STATIC_ROOT")
            and settings.STATIC_ROOT
            and os.path.exists(os.path.join(settings.STATIC_ROOT, target))
        ):
            if relative:
                found = os.path.join(settings.STATIC_URL, target)
            else:
                found = target
            break

    # Return target template
    if found:
        # Return the one we found
        return found
    else:
        # We didn't find any, return default one
        return default


def direct_to_template(request, template, lang):
    template = get_template(template, request.user, lang)
    return render(request, template, lang)


def model_inspect(obj):
    """
    Analize itself looking for special information, right now it returns:
    - Application name
    - Model name
    """
    # Prepare the information object
    info = {}
    if hasattr(obj, "_meta"):
        info["verbose_name"] = getattr(obj._meta, "verbose_name", None)
    else:
        info["verbose_name"] = None

    # Get info from the object
    if hasattr(obj, "model") and obj.model:
        model = obj.model
    else:
        model = obj.__class__

    namesp = str(model)
    namesp = namesp.replace("<class ", "").replace(">", "").replace("'", "").split(".")

    # Remember information
    info["appname"] = namesp[-3]
    info["modelname"] = namesp[-1]
    info["model"] = model

    # Return the info
    return info


def upload_path(instance, filename):
    """
    This method is created to return the path to upload files. This path
    must be different from any other to avoid problems.
    """
    path_separator = "/"
    date_separator = "-"
    ext_separator = "."
    empty_string = ""
    # get the model name
    model_name = model_inspect(instance)["modelname"]

    # get the string date
    date = datetime.now().strftime("%Y-%m-%d").split(date_separator)
    curr_day = date[2]
    curr_month = date[1]
    curr_year = date[0]

    split_filename = filename.split(ext_separator)
    filename = empty_string.join(split_filename[:-1])
    file_ext = split_filename[-1]

    new_filename = empty_string.join(
        [filename, str(random.random()).split(ext_separator)[1]],
    )
    new_filename = ext_separator.join([new_filename, file_ext])
    string_path = path_separator.join(
        [model_name, curr_year, curr_month, curr_day, new_filename],
    )
    # the path is built using the current date and the modelname
    return string_path


def get_class(func) -> type[View] | None:
    if not getattr(func, "__closure__", None):
        return None

    for closure in func.__closure__:
        contents = closure.cell_contents

        if not contents:
            continue

        if getattr(contents, "__bases__", None) and issubclass(contents, View):
            return contents

        result = get_class(contents)
        if result:
            return result

    return None


def get_client_ip(
    request: HttpRequest,
    trusted_proxies: int | None = None,
) -> str | None:
    """Client IP address, tolerant of reverse proxies.

    ``trusted_proxies`` is the number of trusted hops sitting in front of the
    application: 1 for a single nginx, 2 for CDN + nginx, and 0 or less to
    distrust proxy headers entirely.  It defaults to the
    ``CODENERIX_TRUSTED_PROXIES`` setting, or 1 when that is not set.

    ``X-Forwarded-For`` is read from the RIGHT.  Nginx's
    ``$proxy_add_x_forwarded_for`` APPENDS the peer address to whatever the
    client sent, so the leftmost entry is attacker controlled while the
    rightmost was always written by the proxy itself.
    """
    hops: int = (
        getattr(settings, "CODENERIX_TRUSTED_PROXIES", 1)
        if trusted_proxies is None
        else trusted_proxies
    )

    # No trusted proxies means no proxy header is to be believed.
    if hops < 1:
        return request.META.get("REMOTE_ADDR")

    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        parts = [part.strip() for part in xff.split(",") if part.strip()]
        if parts:
            return parts[max(0, len(parts) - hops)]

    # No XFF: X-Real-IP is overwritten by the proxy and is not appendable.
    real = request.META.get("HTTP_X_REAL_IP")
    if real:
        return real.strip()

    return request.META.get("REMOTE_ADDR")


def clean_memcache_item(key, item):
    # clean item from key
    result = cache.get(key)
    if result is not None and item in result:
        result.pop(item)
        cache.set(key, result)


class CodenerixEncoder:
    codenerix_numeric_dic = {
        # Basic dicts
        "num": "0123456789",
        "alpha": "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "alphanc": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "alphanum": "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "alphanumnc": "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",  # noqa: E501
        # Original dicts
        "hex36": "ENWR6MV71JOQHADUGFCYZ25X3B4L0KPTSI98",
        "hex16": "54BEF80D1C96A732",
        "hexz17": "Z0123456789ABCDEF",
    }

    def list_encoders(self):
        return self.codenerix_numeric_dic.keys()

    def numeric_encode(self, number, dic="hex36", length=None, cfill=None):
        # Get predefined dictionary
        if dic in self.codenerix_numeric_dic:
            dic = self.codenerix_numeric_dic[dic]

        # Integrity check to dic
        nr = ""
        for c in dic:
            if c not in nr:
                nr += c
            else:
                raise OSError(__("ERROR: dic has repeated elements"))

        # If no cfill
        if cfill is None:
            cfill = dic[0]

        # Find lenght
        ldic = len(dic)

        # Initialize
        string = ""
        div = ldic + 1

        # Process number
        while div >= ldic:
            div = int(number / ldic)
            mod = number % ldic
            string += dic[mod]
            number = div

        # If something left behind
        if div:
            string += dic[div]

        # Fill the string if requested
        if length:
            string += cfill * (length - len(string))

        # Return the reverse string
        return string[::-1]

    def numeric_decode(self, string, dic="hex36"):
        # Get predefined dictionary
        if dic in self.codenerix_numeric_dic:
            dic = self.codenerix_numeric_dic[dic]

        # For each character in the string
        first = True
        number = 0
        for c in string:
            # Not the first loop
            if not first:
                number *= len(dic)
            else:
                first = False

            # Attach the character
            number += dic.index(c)

        # Return the final resulting number
        return number


class InMemoryZip:
    """
    # Compress
    imz = InMemoryZip()
    imz.append("info.dat", data).append("test.txt","asdfasfdsaf")
    datazip = imz.read()

    # Get FILE pointer and read() from it
    FILE = imz.get_fp()
    FILE.read()

    # Uncompress
    imz = InMemoryZip(datazip)$
    info_unzipped = imz.get("info.dat")
    """

    def __init__(self, data=None):
        # Create the in-memory file-like object
        self.in_memory_zip = io.BytesIO()
        if data:
            self.in_memory_zip.write(data)
            self.in_memory_zip.seek(0)

    def get_fp(self):
        self.in_memory_zip.seek(0)
        return self.in_memory_zip

    def append(self, filename_in_zip, file_contents):
        """
        Appends a file with name filename_in_zip and contents of
        file_contents to the in-memory zip.
        """
        # Set the file pointer to the end of the file
        self.in_memory_zip.seek(-1, io.SEEK_END)

        # Get a handle to the in-memory zip in append mode
        zf = zipfile.ZipFile(
            self.in_memory_zip,
            "a",
            zipfile.ZIP_DEFLATED,
            False,
        )

        # Write the file to the in-memory zip
        zf.writestr(filename_in_zip, file_contents)

        # Mark the files as having been created on Windows so that
        # Unix permissions are not inferred as 0000
        for zfile in zf.filelist:
            zfile.create_system = 0

        # Close the ZipFile
        zf.close()

        # Rewind the file
        self.in_memory_zip.seek(0)

        return self

    def get(self, filename):
        self.in_memory_zip.seek(0)
        zf = zipfile.ZipFile(
            self.in_memory_zip,
            "r",
            zipfile.ZIP_DEFLATED,
            False,
        )
        fp = zf.open(filename)
        data = fp.read()
        # Close the ZipFile
        zf.close()
        # Return the result
        return data

    def size(self):
        size = self.in_memory_zip.seek(-1, io.SEEK_END)
        self.in_memory_zip.seek(0)
        return size

    def read(self):
        """Returns a string with the contents of the in-memory zip."""
        self.in_memory_zip.seek(0)
        return self.in_memory_zip.read()

    def writetofile(self, filename):
        """Writes the in-memory zip to a file."""
        f = open(filename, "wb")
        f.write(self.read())
        f.close()


def remove_getdisplay(field_name):
    """
    for string 'get_FIELD_NAME_display' return 'FIELD_NAME'
    """
    str_ini = "get_"
    str_end = "_display"
    if str_ini == field_name[0 : len(str_ini)] and str_end == field_name[(-1) * len(str_end) :]:
        field_name = field_name[len(str_ini) : (-1) * len(str_end)]
    return field_name


def trace_json_error(struct, path=None):
    if path is None:
        path = []
    found = None
    kind = type(struct)
    if kind is dict:
        for key in struct:
            found = trace_json_error(struct[key], path + [key])
            if found:
                break
    elif kind is list:
        idx = 0
        for element in struct:
            found = trace_json_error(element, path + [str(idx)])
            if found:
                break
            idx += 1
    else:
        try:
            json.dumps(struct, cls=DjangoJSONEncoder)
        except Exception:
            found = path

    # Return result
    return found


def qobject_builder_string_search(valid_fields, text, conditions="icontains"):
    fields = None
    for word in text.split(" "):
        if word and word[0] == "-":
            word = word[1:]
            neg = True
        else:
            neg = False

        temp = None
        for tfield in valid_fields:
            qobject = Q(**{f"{tfield}__{conditions}": word})
            if temp:
                temp |= qobject
            else:
                temp = qobject

        if temp:
            if neg:
                temp = ~Q(temp)

            if fields:
                fields &= temp
            else:
                fields = temp
    return fields


def form_answer(status, answer):
    # Normalize answer
    if "__pk__" not in answer:
        answer["__pk__"] = None
    if "__str__" not in answer:
        answer["__str__"] = "OK"

    # Encode answer
    answer_encoded = urlsafe_base64_encode(
        str.encode(json.dumps(answer, cls=DjangoJSONEncoder)),
    )

    # Build success URL
    success_url = reverse_lazy(
        "CDNX_status",
        kwargs={"status": "accept", "answer": answer_encoded},
    )

    # Return response
    return HttpResponseRedirect(success_url)


def JSONEncoder_newdefault(  # noqa: N802
    kind=None,
):
    """
    JSON Encoder newdfeault is a wrapper capable of encoding several kinds
    Usage:
        from codenerix.helpers import JSONEncoder_newdefault
        JSONEncoder_newdefault()
    """
    if kind is None:
        kind = ["uuid", "datetime", "date", "time", "decimal", "user"]
    JSONEncoder_olddefault = json.JSONEncoder.default  # noqa: N806

    def JSONEncoder_wrapped(self, o):  # noqa: N802
        """
        json.JSONEncoder.default = JSONEncoder_newdefault
        """
        if ("uuid" in kind) and isinstance(o, UUID):
            return str(o)
        if ("datetime" in kind) and isinstance(o, datetime):
            return str(o)
        if ("date" in kind) and isinstance(o, date):
            return str(o)
        if ("time" in kind) and isinstance(o, time.struct_time):
            return datetime.fromtimestamp(time.mktime(o))
        if ("decimal" in kind) and isinstance(o, Decimal):
            return str(o)
        if "user" in kind:
            if isinstance(o, User):
                return o.username
            elif isinstance(o, AnonymousUser):
                return None
        return JSONEncoder_olddefault(self, o)

    json.JSONEncoder.default = JSONEncoder_wrapped


def context_processors_update(context, request):
    """
    Update context with context_processors from settings
    Usage:
        from codenerix.helpers import context_processors_update
        context_processors_update(context, self.request)
    """
    for template in settings.TEMPLATES:
        for context_processor in template["OPTIONS"]["context_processors"]:
            path = context_processor.split(".")
            name = path.pop(-1)
            processor = getattr(
                importlib.import_module(".".join(path)),
                name,
                None,
            )
            if processor:
                context.update(processor(request))
    return context


class SearchFAutoFilter:
    """
    Class for helping buildin filters
    """

    @classmethod
    def factory(cls, field, label):
        return (
            label,
            cls.get_lambda(field),
            cls.get_options(),
        )

    @classmethod
    def get_options(cls):
        return [(f"{operation}{value}", label) for (label, operation, value) in cls.options]  # pyright: ignore[reportAttributeAccessIssue]

    @classmethod
    def get_lambda(cls, counterfield):
        def filtercount(filtering):
            filt = {counterfield: 0}
            for _, operation, value in cls.options:  # pyright: ignore[reportAttributeAccessIssue]
                key = f"{operation}{value}"
                if filtering == key:
                    if operation is None:
                        filt = {f"{counterfield}": value}
                    else:
                        filt = {f"{counterfield}__{operation}": value}
                    break
            print(filt)
            return Q(**filt)

        return filtercount


class DateRangeFilter:
    """
    Class for helping buildin daterange filters
    """

    @classmethod
    def factory(cls, field, label):
        return (
            label,
            lambda x: Q(
                **daterange_filter(x, field),
            ),
            "daterange",
        )


class DateRangeFilterInterval:
    """
    Daterange filter over two fields: keeps the rows whose interval
    [field_ini, field_end] lies inside the picked range (not mere overlap)
    """

    @classmethod
    def factory(
        cls, field_ini: str, field_end: str, label: str
    ) -> tuple[str, Callable[[dict[str, datetime | str]], Q], str]:
        return (
            label,
            lambda x: Q(
                **daterange_filter(x, field_ini, field_end),
            ),
            "daterange",
        )


def otpauth(issuer, label, secret):
    if secret and pyotp:
        return pyotp.totp.TOTP(secret).provisioning_uri(
            name=label,
            issuer_name=issuer,
        )
    else:
        return None


# Views offered by obj_to_html(), in their default order ("simple" is the
# classic nested-list rendering, the only one that works without AngularJS)
OBJ_TO_HTML_VIEWS: tuple[str, ...] = (
    "tree",
    "table",
    "query",
    "flat",
    "schema",
    "columns",
    "source",
    "simple",
)

# Containers nested deeper than this are shown as OBJ_TO_HTML_CUT instead of
# being rendered: the renderers recurse once per level, and deep enough data
# would raise RecursionError
OBJ_TO_HTML_MAX_NESTING = 100
OBJ_TO_HTML_CUT = "[...]"

# Scoped styles for the viewer, shipped inside its own output so projects do
# not need to include a new stylesheet
_OBJ_VIEWER_CSS = (
    ".cdnx-objviewer .cdnx-ov-bar{margin-bottom:10px}"
    ".cdnx-objviewer .cdnx-ov-bar .btn{color:#333;background-color:#fff;"
    "border-color:#ccc}"
    ".cdnx-objviewer .cdnx-ov-bar .btn.active{color:#fff;"
    "background-color:#337ab7;border-color:#2e6da4}"
    ".cdnx-objviewer .cdnx-ov-mono{font-family:Menlo,Monaco,Consolas,"
    '"Courier New",monospace;font-size:12px}'
    # Clickable items are <button>s for the keyboard: drop the native look
    ".cdnx-objviewer .cdnx-ov-btn{border:0;margin:0;cursor:pointer}"
    ".cdnx-objviewer .cdnx-ov-btn:not(.label){background:transparent;"
    "padding:0;font:inherit;color:inherit;text-align:inherit}"
    ".cdnx-objviewer .cdnx-ov-btn.cdnx-ov-key{color:#31708f}"
    ".cdnx-objviewer .cdnx-ov-muted{color:#999}"
    ".cdnx-objviewer .cdnx-ov-btn.cdnx-ov-toggle{display:inline-block;"
    "width:14px;color:#777}"
    ".cdnx-objviewer mark{background:#fcf8e3;padding:0}"
    ".cdnx-objviewer .cdnx-ov-chip{display:inline-block;"
    "margin:0 2px 2px 0}"
    ".cdnx-objviewer .cdnx-ov-cols{display:flex;overflow-x:auto;"
    "border:1px solid #ddd}"
    ".cdnx-objviewer .cdnx-ov-col{min-width:160px;border-right:1px solid #ddd}"
    ".cdnx-objviewer .cdnx-ov-btn.cdnx-ov-item{padding:3px 8px;width:100%;"
    "display:flex;justify-content:space-between}"
    ".cdnx-objviewer .cdnx-ov-btn.cdnx-ov-item.active{background:#337ab7;"
    "color:#fff}"
    ".cdnx-objviewer .cdnx-ov-btn.cdnx-ov-sort{display:block;width:100%;"
    "white-space:nowrap}"
    ".cdnx-objviewer .cdnx-ov-level{min-width:34px;opacity:1;cursor:default}"
    ".cdnx-objviewer .cdnx-ov-kv{margin-bottom:0}"
    ".cdnx-objviewer .cdnx-ov-kvkey{width:1%;white-space:nowrap}"
    ".cdnx-objviewer pre{font-size:12px}"
    ".cdnx-objviewer.cdnx-ov-wrap{word-break:break-all;"
    "overflow-wrap:break-word}"
    ".cdnx-objviewer.cdnx-ov-wrap pre{white-space:pre-wrap}"
)


def _obj_viewer_labels() -> dict[str, str]:
    """
    Texts shown by the AngularJS viewer, translated on the server because the
    static partial has no translation mechanism of its own
    """
    return {
        "tree": str(__("Tree")),
        "table": str(__("Table")),
        "query": str(__("Query")),
        "flat": str(__("Flat")),
        "schema": str(__("Schema")),
        "columns": str(__("Columns")),
        "source": str(__("Source")),
        "simple": str(__("Simple")),
        "search": str(__("Search in keys and values")),
        "level": str(__("Level")),
        "visible_keys": str(__("Visible keys")),
        "expand": str(__("Expand")),
        "collapse": str(__("Collapse")),
        "rows_of": str(__("rows of")),
        "filter": str(__("filter")),
        "results": str(__("results")),
        "bad_filter": str(__("Invalid filter")),
        "filter_flat": str(__("Filter by path or value")),
        "leaves": str(__("leaves")),
        "path": str(__("Path")),
        "type": str(__("Type")),
        "value": str(__("Value")),
        "types": str(__("Types")),
        "count": str(__("Occurrences")),
        "examples": str(__("Examples")),
        "copy": str(__("Copy")),
        "copied": str(__("Copied")),
        "show_raw": str(__("Show original XML")),
        "show_json": str(__("Show JSON")),
    }


def _obj_detect(obj: Any, depth: int) -> tuple[str, Any]:
    """
    Decide how obj_to_html() reads an object: a string is tried as JSON and
    then as XML while there is depth left, anything else is a Python object
    """
    if depth and isinstance(obj, str):
        try:
            return ("JSON", json.loads(obj))
        except RecursionError:
            # JSON nested too deep for the parser: shown as the plain string
            return ("OBJ", obj)
        except json.JSONDecodeError:
            try:
                return ("XML", minidom.parseString(obj))
            except ExpatError:
                return ("OBJ", obj)
    return ("OBJ", obj)


def _xml_to_tree(node: Any, level: int = 0) -> dict[str, Any] | str:
    """
    Convert an XML element into a dict: attributes as "@name", text as
    "#text" and repeated sibling tags as a list in document order; an
    element nested deeper than OBJ_TO_HTML_MAX_NESTING becomes OBJ_TO_HTML_CUT
    """
    if level >= OBJ_TO_HTML_MAX_NESTING:
        return OBJ_TO_HTML_CUT
    tree: dict[str, Any] = {}
    repeated: set[str] = set()
    texts: list[str] = []
    for name, value in node.attributes.items():
        tree[f"@{name}"] = value
    for child in node.childNodes:
        if child.nodeType == child.ELEMENT_NODE:
            value = _xml_to_tree(child, level + 1)
            name = child.tagName
            if name not in tree:
                tree[name] = value
            elif name in repeated:
                tree[name].append(value)
            else:
                tree[name] = [tree[name], value]
                repeated.add(name)
        elif child.nodeType in (child.TEXT_NODE, child.CDATA_SECTION_NODE):
            if child.data.strip():
                texts.append(child.data.strip())
    if texts:
        tree["#text"] = " ".join(texts)
    return tree


def _obj_to_jsonable(
    obj: Any,
    depth: int,
    detected: tuple[str, Any] | None = None,
    level: int = 0,
) -> Any:
    """
    Turn an object into plain JSON data for the viewer, parsing nested
    JSON/XML strings with the same depth rules as the "simple" view;
    `detected` is what _obj_detect() already returned for obj, `level` the
    nesting of obj in the top object
    """
    kind, pobj = detected if detected is not None else _obj_detect(obj, depth)
    if kind == "XML":
        root = pobj.documentElement
        return {root.tagName: _xml_to_tree(root, level + 1)}
    if isinstance(pobj, (dict, set, frozenset, list, tuple)) and (level >= OBJ_TO_HTML_MAX_NESTING):
        return OBJ_TO_HTML_CUT
    subdepth = depth and (depth - 1)
    sub = level + 1
    if isinstance(pobj, dict):
        out: dict[str, Any] = {}
        for k, v in pobj.items():
            # JSON keys are strings: a key whose text is taken already (1 next
            # to "1") is quoted with repr() until it is free, so no entry is lost
            name = str(k)
            while name in out:
                name = repr(name)
            out[name] = _obj_to_jsonable(v, subdepth, level=sub)
        return out
    if isinstance(pobj, (set, frozenset)):
        # Sets have no order, sort them so the output is deterministic
        return [_obj_to_jsonable(v, subdepth, level=sub) for v in sorted(pobj, key=str)]
    if isinstance(pobj, (list, tuple)):
        return [_obj_to_jsonable(v, subdepth, level=sub) for v in pobj]
    if pobj is None or isinstance(pobj, (bool, int, str)):
        return pobj
    if isinstance(pobj, float):
        # NaN and Infinity are not valid JSON and JSON.parse() would reject them
        return pobj if math.isfinite(pobj) else str(pobj)
    # Decimal, UUID, dates, bytes and anything else keep their exact text
    return str(pobj)


def _obj_viewer(
    obj: Any,
    *,
    depth: int,
    wrap: bool,
    views: tuple[str, ...],
) -> tuple[str, SafeString]:
    """
    Render the AngularJS multi-view viewer, with the "simple" rendering inside
    as the fallback shown wherever the codenerixObjViewer directive is absent
    """
    # Parsed once: the payload and the fallback both start from it
    detected = _obj_detect(obj, depth)
    kind = detected[0]
    payload = {
        "kind": kind,
        "data": _obj_to_jsonable(obj, depth, detected),
        "raw": obj if kind == "XML" else None,
        "labels": _obj_viewer_labels(),
    }
    # Base64 keeps the data out of AngularJS interpolation: a "{{...}}" in a
    # value must never be evaluated as an expression. ASCII escapes let a lone
    # surrogate through, which UTF-8 cannot encode
    encoded = base64.b64encode(
        json.dumps(payload, ensure_ascii=True).encode("ascii"),
    ).decode("ascii")

    doc, tag, text = cast(Any, Doc().tagtext())
    doc.asis("<html>")
    doc.asis("<body>")
    with tag("style"):
        doc.asis(_OBJ_VIEWER_CSS)
    with tag(
        "div",
        ("codenerix-obj-viewer", ""),
        # Where the directive is not registered AngularJS would compile the
        # fallback; ng-non-bindable stops it and lets the directive run
        ("ng-non-bindable", ""),
        ("data-views", ",".join(views)),
        ("data-payload", encoded),
        klass="cdnx-objviewer cdnx-ov-wrap" if wrap else "cdnx-objviewer",
    ):
        obj_to_html(
            obj,
            depth=depth,
            doc=doc,
            tag=tag,
            text=text,
            wrap=wrap,
            _internal=True,
            _detected=detected,
        )
    doc.asis("</body>")
    doc.asis("</html>")
    return (kind, SafeString(doc.getvalue()))


@overload
def obj_to_html(  # pylint: disable=too-many-arguments
    obj: Any,
    *,
    depth: int = 1,
    doc: Doc | None = None,
    tag: Any | None = None,
    text: Any | None = None,
    wrap: bool = True,
    views: Sequence[str] | None = None,
    _internal: Literal[False] = False,
    _detected: tuple[str, Any] | None = None,
    _level: int = 0,
) -> tuple[str, SafeString]: ...


@overload
def obj_to_html(  # pylint: disable=too-many-arguments
    obj: Any,
    *,
    depth: int = 1,
    doc: Doc | None = None,
    tag: Any | None = None,
    text: Any | None = None,
    wrap: bool = True,
    views: Sequence[str] | None = None,
    _internal: Literal[True],
    _detected: tuple[str, Any] | None = None,
    _level: int = 0,
) -> None: ...


def obj_to_html(  # pylint: disable=too-many-arguments
    obj,
    *,
    depth=1,
    doc=None,
    tag=None,
    text=None,
    wrap=True,
    views=None,
    _internal=False,
    _detected=None,
    _level=0,
) -> tuple[str, SafeString] | None:
    """
    Function to convert JSON to HTML

    `views` lists the views offered by the viewer, in order, the first being
    the one shown on load (default: all of OBJ_TO_HTML_VIEWS). Only
    ("simple",) returns the classic nested-list HTML with no AngularJS.

    Dicts and lists nested deeper than OBJ_TO_HTML_MAX_NESTING levels are shown
    as OBJ_TO_HTML_CUT, and a JSON string nested too deep to parse is shown as
    plain text.
    """

    # The viewer wraps the whole document, so only a top-level call builds it
    if doc is None and not _internal:
        selected = OBJ_TO_HTML_VIEWS if views is None else tuple(views)
        unknown = [v for v in selected if v not in OBJ_TO_HTML_VIEWS]
        if not selected or unknown or len(set(selected)) != len(selected):
            raise ValueError(
                f"obj_to_html() views must be a non-empty subset of "
                f"{OBJ_TO_HTML_VIEWS} without repetitions, got {selected!r}",
            )
        if selected != ("simple",):
            return _obj_viewer(obj, depth=depth, wrap=wrap, views=selected)

    # Whoever opens the document closes it, so the tags always pair up
    opened = doc is None
    if opened:
        doc, tag, text = cast(Any, Doc().tagtext())
        doc.asis("<html>")
        doc.asis("<body>")
        if wrap:
            doc.asis(
                '<div style="word-break: break-all; overflow-wrap: break-word;">',
            )

    # If the object is an string, try to convert it (unless the caller did)
    kind, pobj = _detected if _detected is not None else _obj_detect(obj, depth)

    if tag is None or text is None:
        _, tag, text = doc.tagtext()

    if isinstance(pobj, (dict, list)) and _level >= OBJ_TO_HTML_MAX_NESTING:
        # Nested too deep to recurse into: a mark instead of RecursionError
        text(OBJ_TO_HTML_CUT)

    elif isinstance(pobj, dict):
        # If pobj is a dictionary, iterate through its items
        with tag("ul"):
            for key, value in pobj.items():
                with tag("li"):
                    with tag("strong"):
                        text(f"{key}: ")
                    obj_to_html(
                        value,
                        depth=depth and (depth - 1),
                        doc=doc,
                        tag=tag,
                        text=text,
                        wrap=wrap,
                        _internal=True,
                        _level=_level + 1,
                    )

    elif isinstance(pobj, list):
        # If pobj is a list, iterate through its items
        with tag("ul"):
            for item in pobj:
                with tag("li"):
                    obj_to_html(
                        item,
                        depth=depth and (depth - 1),
                        doc=doc,
                        tag=tag,
                        text=text,
                        wrap=wrap,
                        _internal=True,
                        _level=_level + 1,
                    )

    elif pobj is None:
        # If pobj is None, add a text node
        text("None")

    elif kind == "XML":
        # If pobj has a toprettyxml method, assume it's an XML object
        pretty_xml = cast(Any, pobj).toprettyxml(indent="\t")

        # Remove empty lines from the pretty XML
        xml_str = os.linesep.join(
            [s for s in pretty_xml.splitlines() if s.strip()],
        )

        # Escape XML special characters
        xml_str = (
            xml_str.replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>")
            .replace("\t", "&nbsp;&nbsp;&nbsp;&nbsp;")
        )

        # Return the pretty XML string
        # return (kind, SafeString(xml_str))
        doc.asis(xml_str)

    else:
        # Add it as text
        text(str(pobj))

    if opened:
        if wrap:
            doc.asis("</div>")
        doc.asis("</body>")
        doc.asis("</html>")

    if not _internal:
        return (kind, SafeString(doc.getvalue()))
    return None


@dataclass
class VirtualRequest:
    """
    Simulates a Django HttpRequest.

    # --- Example usage ---

    # Import libraries
    from codenerix.helpers import VirtualRequest
    from django.http import QueryDict

    # Simulate a real user if needed
    from django.contrib.auth.models import User
    test_user = User(username="testuser")
    test_user.is_authenticated = True

    req = VirtualRequest(
        method="POST",
        scheme="https",
        host="myapi.com",
        path="/items/123/",
        user=test_user,
        GET=QueryDict("filter=new&tag=python&tag=django"),
        POST=QueryDict("name=new_item&quantity=5"),
        headers={"x-api-key": "secret123"},
        body=b'{"raw": "data"}',
    )

    print(f"Absolute URL: {req.build_absolute_uri()}")
    print(f"User: {req.user.username}")
    print(f"X-Api-Key Header: {req.headers.get('x-api-key')}")
    print(f"Tag values: {req.GET.getlist('tag')}")
    print(f"POST Name: {req.POST.get('name')}")

    # Set this virtual request into an object as a codenerix_request attribute
    obj.codenerix_request = self

    """

    # Main attributes to build the URL
    method: str = "GET"
    scheme: str = "http"
    host: str = "localhost:8000"
    path: str = "/"

    # Request data (using Django's real types)
    GET: QueryDict = field(default_factory=QueryDict)
    POST: QueryDict = field(default_factory=QueryDict)
    FILES: dict[str, SimpleUploadedFile] = field(default_factory=dict)

    # Headers, cookies, and body
    headers: dict[str, str] = field(default_factory=dict)
    COOKIES: dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    # User and session
    user: Any = field(default_factory=AnonymousUser)
    session: dict[str, Any] = field(default_factory=dict)

    # Default META dictionary for advanced cases
    META: dict[str, Any] = field(default_factory=dict)

    def get_full_path(self) -> str:
        """
        Returns the path with the query string.
        """
        query_string = self.GET.urlencode()
        return f"{self.path}{'?' if query_string else ''}{query_string}"

    def build_absolute_uri(self, location: str | None = None) -> str:
        """
        Builds an absolute URL using scheme and host.
        """
        if not location:
            location = self.get_full_path()

        # Si la location ya es absoluta, la devolvemos
        if location.startswith("http://") or location.startswith("https://"):
            return location

        return f"{self.scheme}://{self.host}{location}"

    def __post_init__(self):
        """
        Post-initialization adjustments.
        """
        self.method = self.method.upper()
        self.META.setdefault("REQUEST_METHOD", self.method)
        self.META.setdefault("HTTP_HOST", self.host)
