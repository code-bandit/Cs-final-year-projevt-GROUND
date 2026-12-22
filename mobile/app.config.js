// Adds the Firebase file for Android push (D-034) only once it exists, so builds work before Firebase is set up.
const fs = require("fs");
const path = require("path");

module.exports = ({ config }) => {
  const firebase = path.join(__dirname, "google-services.json");
  return {
    ...config,
    android: { ...config.android, ...(fs.existsSync(firebase) ? { googleServicesFile: "./google-services.json" } : {}) },
  };
};
