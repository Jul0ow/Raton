"""Exemples de raton-configuration-secret-journalise. Jamais exécutés."""

import logging

logger = logging.getLogger(__name__)


def connexion(self, user, token, api_token, password, reglages, token_count, next_page_token):
    # ruleid: raton-configuration-secret-journalise
    logger.info(token)
    # ruleid: raton-configuration-secret-journalise
    logging.debug("jeton %s", api_token)
    # ruleid: raton-configuration-secret-journalise
    print(f"mdp={password}")
    # ruleid: raton-configuration-secret-journalise
    self.logger.error(f"refus pour {user.id} avec {user.password}")
    # ruleid: raton-configuration-secret-journalise
    logging.getLogger("app").warning("clé " + reglages.secret_key)
    # ruleid: raton-configuration-secret-journalise
    logger.info("jeton {}".format(reglages.api_token.get_secret_value()))

    # ok: raton-configuration-secret-journalise
    logger.info("token")
    # ok: raton-configuration-secret-journalise
    logger.info("token expiré")
    # ok: raton-configuration-secret-journalise
    logger.info(token_count)
    # ok: raton-configuration-secret-journalise
    logger.info("page suivante %s", next_page_token)
    # ok: raton-configuration-secret-journalise
    logger.info("connexion de %s", user.id)
    # ok: raton-configuration-secret-journalise
    self.coffre.log_in(password)
    # ok: raton-configuration-secret-journalise
    print("mot de passe refusé")
