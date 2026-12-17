import datetime
from typing import Optional
from typing import TYPE_CHECKING

import flask
from flask_jwt_extended import create_access_token
from flask_jwt_extended import decode_token
from flask_jwt_extended import get_jwt_identity
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError
from pydantic import SecretStr
from shakenfist_utilities import logs  # noreorder

from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.exceptions import CannotParseJWTIdentity
from shakenfist.external_api import scopes as api_scopes

if TYPE_CHECKING:
    from shakenfist.namespace import Namespace


LOG, _ = logs.setup(__name__)


def create_token(
    ns: 'Namespace', keyname: str, nonce: SecretStr,
    duration: int = config.API_TOKEN_DURATION,
    scopes: Optional[list[str]] = None
) -> dict[str, str | int]:
    # NOTE(mikal): the "identity" here must be a string, which was not always
    # true for tokens we issued.
    #
    # Scopes are copied from the minting key into the token, so that
    # enforcement is a set membership test on the token rather than a
    # key lookup per request. A key with no scopes recorded -- which is
    # every key predating the federation work -- mints a wildcard
    # token, so nothing an operator already has changes behaviour.
    #
    # Note that tokens issued before this claim existed carry no
    # 'scopes' at all. api_scopes.satisfies() treats a missing claim as
    # wildcard for exactly that reason: refusing them would invalidate
    # every token in flight across an upgrade.
    #
    # None and an empty list mean different things here and must not be
    # conflated. None is "no scopes recorded", which is every legacy
    # key, and mints a wildcard. [] is "recorded as granting nothing",
    # and must mint a token which satisfies nothing. Testing scopes for
    # truthiness makes an empty grant mean total access, which is the
    # worst direction for an authorisation bug to fail in.
    #
    # The nonce arrives wrapped and is unwrapped here, which is the only
    # place it legitimately becomes a plain string. Getting this wrong
    # fails loudly rather than silently: a masked nonce in the claim
    # never matches the stored one, so verify_token() rejects every
    # request minted from the key.
    claims = {
        'iss': config.ZONE,
        'nonce': nonce.get_secret_value(),
        'scopes': (list(scopes) if scopes is not None
                   else [api_scopes.WILDCARD])
    }
    token = create_access_token(
        identity=f'{ns.uuid}:{keyname}',
        additional_claims=claims,
        expires_delta=datetime.timedelta(minutes=duration))
    # NOTE(mikal): neither the token nor the nonce may appear in the
    # event. An event is readable by anyone who can read the namespace.
    # A JWT there is a credential anyone reading it can replay until it
    # expires, and the nonce is the revocation handle -- publishing it
    # tells a reader which of their captured tokens are still live, and
    # confirms a rotation has not happened yet.
    ns.add_event(
        EVENT_TYPE_AUDIT, 'token created from key',
        extra={'keyname': keyname})
    return {
        'access_token': token,
        'token_type': 'Bearer',
        'expires_in': duration * 60
    }


def identity_from_request() -> Optional[str]:
    """The identity on this request's token, where one can be read.

    This is the reader for the request log, which runs before
    require_jwt() and on public routes too, so get_jwt_identity() --
    which needs a verified token already in the request context -- is
    not available to it. A request with no token, or one carrying a
    token nothing can read, legitimately has no identity.

    The claim name is read from the configuration create_token() minted
    under rather than named here. flask_jwt_extended filed the identity
    under 'identity' in its 3.x series and under 'sub' from 4.x, so the
    hardcoded read this replaces was correct when written and named
    nobody from the 4.4.3 upgrade onwards (issue 5312).
    """
    auth = flask.request.headers.get('Authorization')
    if not auth:
        return None

    try:
        claims = decode_token(auth.split(' ')[1])
    except (IndexError, RuntimeError, PyJWTError, JWTExtendedException) as e:
        # Refusing an unreadable token is require_jwt()'s job, not this
        # function's, but it must not look like a request which presented
        # nothing: a bare 'except Exception: pass' is why issue 5312 read
        # as unauthenticated traffic for four years. The arm names what
        # the body raises -- a header with no second word, a token which
        # will not decode or verify, and an application with no JWT
        # manager -- and a token lacking the configured identity claim
        # arrives here as well, because decode_token() requires it.
        LOG.with_fields({'error': str(e)}).debug(
            'Could not read an identity from the presented token')
        return None

    return claims.get(flask.current_app.config['JWT_IDENTITY_CLAIM'])


def parse_jwt_identity() -> list[str]:
    ident_string = get_jwt_identity()
    ident = ident_string.split(':')
    if len(ident) != 2:
        raise CannotParseJWTIdentity(f'Cannot parse identity "{ident_string}"')
    return ident


def request_namespace() -> str:
    return parse_jwt_identity()[0]
