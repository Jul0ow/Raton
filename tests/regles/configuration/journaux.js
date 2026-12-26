// Exemples de raton-configuration-secret-journalise-js. Jamais exécutés.

export function connexion(password, session, tokenCount, logger, erreur) {
  // ruleid: raton-configuration-secret-journalise-js
  console.log(password);
  // ruleid: raton-configuration-secret-journalise-js
  console.log("jeton", session.accessToken);
  // ruleid: raton-configuration-secret-journalise-js
  logger.debug(`jeton ${session.accessToken}`);
  // ruleid: raton-configuration-secret-journalise-js
  logger.debug(`jeton ${session.accessToken} reçu`);
  // ruleid: raton-configuration-secret-journalise-js
  logger.info(`${password}`);
  // ruleid: raton-configuration-secret-journalise-js
  logger.info(`mdp ${password}`);
  // ruleid: raton-configuration-secret-journalise-js
  logger.debug(password);
  // ruleid: raton-configuration-secret-journalise-js
  logger.info(`${session.accessToken}`);
  // ruleid: raton-configuration-secret-journalise-js
  logger.info(`mdp ${password} reçu`);
  // ruleid: raton-configuration-secret-journalise-js
  console.error("mdp " + password);

  // ok: raton-configuration-secret-journalise-js
  console.log("mot de passe refusé");
  // ok: raton-configuration-secret-journalise-js
  console.log("password");
  // ok: raton-configuration-secret-journalise-js
  console.log(tokenCount);
  // ok: raton-configuration-secret-journalise-js
  console.error(erreur.message);
}
