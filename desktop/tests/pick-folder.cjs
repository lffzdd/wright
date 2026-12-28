// Loaded before the app: the system's folder window cannot be operated from a test.
const { dialog } = require("electron");
dialog.showOpenDialog = () => Promise.resolve({ canceled: false, filePaths: [process.env.PICK_FOLDER] });
